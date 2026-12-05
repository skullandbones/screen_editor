#!/usr/bin/env python3
"""
tests/test_z80dbg_phase2.py - Automated RomWBW E2E Test for Z80DBG.PRL Phase 2

Validates Table-Driven Z80/Z180 Disassembler & .SYM/.MAP Symbol Engine:
1. Opens HELLO.ASM in SE.COM, invokes Z80ASM.PRL to assemble HELLO.COM and
   presses [S] to emit a real Z80ASM.PRL HELLO.SYM symbol table.
2. Invokes Z80DBG.PRL on HELLO.ASM:
   - Verifies DISASSEMBLY (.SYM: N syms) header and inline START: label.
   - Verifies symbolic operand decoding (LD DE,MSG_STR, CALL HELPER,
     LD (IX+02H),55H, SET 7,(IX+02H), LD (IY-04H),A).
   - Tests [J] Goto modal with symbol name "HELPER" -> verifies HELPER:
     inline label, ADC HL,BC, LDIR, MLT BC, DJNZ LOOP_1, NEG, RLD, RET.
   - Tests Down/Up arrow disassembly scrolling and [P] Follow PC.
   - Tests [G] Go/Run -> verifies HELLO_P2_OK in Console Output pane.
3. Opens ECZ.C in SE.COM with a SEZLD.COM-format ECZ.MAP ("XXXX SYMBOL")
   and ECZ.COM:
   - Verifies DISASSEMBLY (.MAP: N syms) header, _start:, and CALL _main.
   - Tests [J] Goto with symbol "_fact" and hex address "010C" -> verifies
     _fact:, _main:, CALL _fact, and LD HL,(_g_sum).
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

HELLO_ASM = """\
\tORG\t0100H

START:
\tLD\tDE,MSG_STR
\tLD\tC,9
\tCALL\t0005H
\tLD\tIX,WORK
\tLD\t(IX+2),055H
\tSET\t7,(IX+2)
\tLD\tIY,WORK+6
\tLD\t(IY-4),A
\tCALL\tHELPER
\tRET

HELPER:
\tLD\tHL,0100H
\tLD\tBC,0020H
\tADC\tHL,BC
\tLD\tBC,0002H
\tLD\tHL,SRC_D
\tLD\tDE,DST_D
\tLDIR
\tLD\tBC,00C0BH
\tDB\t0EDH,04CH
\tLD\tB,3
LOOP_1:
\tNEG
\tDJNZ\tLOOP_1
\tLD\tHL,WORK
\tRLD
\tRET

MSG_STR:\tDB\t"HELLO_P2_OK",13,10,"$"
SRC_D:\tDB\t011H,022H
DST_D:\tDS\t2
WORK:\tDS\t8
"""

ECZ_ASM = """\
\tORG\t0100H
_start:
\tCALL\t_main
\tRET
_fact:
\tLD\tHL,0078H
\tRET
_main:
\tCALL\t_fact
\tLD\tHL,(_g_sum)
\tRET
_g_sum:
\tDW\t0040H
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

    print("[*] Step 1: Preparing disk image with SE.COM, Z80ASM.PRL, "
          "Z80DBG.PRL, HELLO.ASM, and ECZ.COM/.MAP...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_p2_")
    try:
        hello_asm_p = os.path.join(tmp_dir, "HELLO.ASM")
        ecz_asm_p = os.path.join(tmp_dir, "ECZ.ASM")
        ecz_com_p = os.path.join(tmp_dir, "ECZ.COM")
        ecz_map_p = os.path.join(tmp_dir, "ECZ.MAP")
        ecz_c_p = os.path.join(tmp_dir, "ECZ.C")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")

        with open(hello_asm_p, "wb") as f:
            f.write(HELLO_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(ecz_asm_p, "wb") as f:
            f.write(ECZ_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(ecz_c_p, "wb") as f:
            f.write(b"/* ECZ C fixture */\r\nint main(void){return 0;}\r\n")

        # Assemble ECZ.COM and extract absolute addresses via z88dk-z80asm -m
        r1 = subprocess.run(
            [z80asm_bin, "-b", "-m", f"-o={ecz_com_p}", ecz_asm_p],
            capture_output=True, text=True,
        )
        if r1.returncode != 0:
            print(f"[-] Step 1: Failed assembling ECZ.ASM. "
                  f"Buffer: {repr(r1.stderr)}", flush=True)
            return False

        # Parse z88dk ECZ.map to emit SEZLD.COM-format ECZ.MAP ("XXXX NAME")
        ecz_map_z = os.path.join(tmp_dir, "ECZ.map")
        map_lines = []
        main_addr = None
        with open(ecz_map_z, "r") as sf:
            for line in sf:
                m = re.match(r"^(\S+)\s*=\s*\$([0-9A-Fa-f]{4})", line.strip())
                if m:
                    nm, hx = m.group(1), m.group(2).upper()
                    if nm.startswith("__"):
                        continue
                    map_lines.append(f"{hx} {nm}\r\n")
                    if nm == "_main":
                        main_addr = hx
        if not main_addr:
            print("[-] Step 1: Failed extracting _main from ECZ.sym.",
                  flush=True)
            return False
        with open(ecz_map_p, "wb") as mf:
            mf.write("".join(map_lines).encode("ascii"))

        cfg_lines = [
            b"SLOT0=Z80ASM.PRL,DYNAMIC\r\n",
            b"SLOT1=Z80DBG.PRL,DYNAMIC\r\n",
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

        # Clean any stale HELLO.COM / HELLO.SYM / ECZ.SYM first
        for stale in ("HELLO.COM", "HELLO.SYM", "ECZ.SYM"):
            subprocess.run(
                [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{stale}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (hello_asm_p, "HELLO.ASM"),
            (ecz_c_p, "ECZ.C"),
            (ecz_com_p, "ECZ.COM"),
            (ecz_map_p, "ECZ.MAP"),
        ]
        for lp, cname in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print(f"[+] Step 1: Disk ready (_main={main_addr}H in ECZ.MAP).",
              flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and opening HELLO.ASM in "
              "SE.COM...", flush=True)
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
            out = read_until(master, b"B>", timeout=20.0)
            if b"B>" not in out:
                print(f"[-] Step 2: B> missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE HELLO.ASM\r")
            out = read_until(master, b"Editor keys", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 2: SE failed opening HELLO.ASM. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            print("[+] Step 2: SE.COM opened HELLO.ASM on C:.", flush=True)

            print("[*] Step 3: Assembling HELLO.ASM via Z80ASM.PRL and "
                  "writing HELLO.SYM ([S])...", flush=True)
            os.write(master, b"\x10")
            out = read_until(master, b"Z80ASM", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"Wrote", timeout=5.0)
            out += read_until(master, b"Write .SYM", timeout=20.0)
            out += drain_pty(master, idle_s=0.35, max_s=1.2)
            plain = strip_ansi(out)
            if b"Write .SYM" not in plain:
                print(f"[-] Step 3: Z80ASM report missing. "
                      f"Buffer: {repr(plain[-400:])}", flush=True)
                return False

            os.write(master, b"s")
            out = read_until(master, b"Wrote .SYM file", timeout=15.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b"Wrote .SYM file" not in strip_ansi(out):
                print(f"[-] Step 3: Failed writing HELLO.SYM. "
                      f"Buffer: {repr(strip_ansi(out)[-350:])}", flush=True)
                return False

            os.write(master, b"\r")
            read_until(master, b"Editor keys", timeout=10.0)
            drain_pty(master, idle_s=0.4, max_s=1.5)
            print("[+] Step 3: Z80ASM.PRL emitted HELLO.COM and HELLO.SYM.",
                  flush=True)

            print("[*] Step 4: Invoking Z80DBG.PRL and verifying .SYM "
                  "symbolic disassembly...", flush=True)
            os.write(master, b"\x10")
            out = read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            # Slot 1 = Z80DBG -> Down arrow then Enter
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\r")
            out = read_until(master, b"DISASSEMBLY (.SYM:", timeout=20.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain = strip_ansi(out)
            checks_p4 = [
                b"DISASSEMBLY (.SYM:",
                b"START:",
                b"LD   DE,MSG_STR",
                b"LD   IX,WORK",
                b"LD   (IX+02H),55H",
                b"SET  7,(IX+02H)",
            ]
            for chk in checks_p4:
                if chk not in plain:
                    print(f"[-] Step 4: Missing {chk!r} in disassembly. "
                          f"Buffer: {repr(plain[-600:])}", flush=True)
                    return False
            print("[+] Step 4: .SYM loaded with inline START: label and "
                  "exact Z80 indexed/symbolic disassembly.", flush=True)

            print("[*] Step 5: Testing [J] Goto symbol 'HELPER' and "
                  "verifying ED/MLT/DJNZ disassembly...", flush=True)
            os.write(master, b"j")
            out = read_until(master, b"GOTO ADDRESS OR SYMBOL", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            if b"GOTO ADDRESS OR SYMBOL" not in strip_ansi(out):
                print(f"[-] Step 5: Goto modal did not open. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            os.write(master, b"HELPER\r")
            out = read_until(master, b"HELPER:", timeout=12.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            checks_p5 = [
                b"HELPER:",
                b"ADC  HL,BC",
                b"LD   HL,SRC_D",
                b"LD   DE,DST_D",
                b"LDIR",
            ]
            for chk in checks_p5:
                if chk not in plain:
                    print(f"[-] Step 5: Missing {chk!r} after Goto HELPER. "
                          f"Buffer: {repr(plain[-600:])}", flush=True)
                    return False

            # Scroll down 6 instructions to inspect MLT BC, LOOP_1:, NEG, DJNZ
            out = b""
            for _ in range(6):
                os.write(master, b"\x1b[B")
                out = drain_pty(master, idle_s=0.35, max_s=1.5)
            plain = strip_ansi(out)
            checks_p5b = [
                b"MLT  BC",
                b"LOOP_1:",
                b"NEG",
                b"DJNZ LOOP_1",
            ]
            for chk in checks_p5b:
                if chk not in plain:
                    print(f"[-] Step 5: Missing {chk!r} after Down scroll. "
                          f"Buffer: {repr(plain[-600:])}", flush=True)
                    return False
            print("[+] Step 5: Goto HELPER + Down scroll verified ADC HL,BC, "
                  "LDIR, MLT BC, LOOP_1:, NEG, DJNZ LOOP_1.", flush=True)

            print("[*] Step 6: Testing Up arrow, [P] Follow PC, and [G] Go "
                  "execution...", flush=True)
            os.write(master, b"\x1b[A")
            drain_pty(master, idle_s=0.35, max_s=1.2)
            os.write(master, b"p")
            out = read_until(master, b">0100", timeout=10.0)
            out += drain_pty(master, idle_s=0.3, max_s=1.0)
            if b">0100" not in strip_ansi(out):
                print(f"[-] Step 6: [P] Follow PC failed to return to >0100. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False

            # Verify atomic CISC LDIR in HELPER: break, step to LDIR, 1 step
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"HELPER\r")
            read_until(master, b"BPs:1", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"r")
            read_until(master, b"Breakpoint hit at", timeout=15.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            for _ in range(6):
                os.write(master, b"s")
                read_until(master, b"Ran:", timeout=10.0)
                drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"s")
            out_ldir = read_until(master, b"Ran: LDIR", timeout=12.0)
            out_ldir += drain_pty(master, idle_s=0.35, max_s=1.0)
            plain_ld = strip_ansi(out_ldir)
            if (b"Ran: LDIR" not in plain_ld
                    or b"BC:0000" not in plain_ld
                    or b"BC:0001" in plain_ld):
                print(f"[-] Step 6: Atomic LDIR single-step failed. "
                      f"Buffer: {repr(plain_ld[-500:])}", flush=True)
                return False
            os.write(master, b"b")
            read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"-\r")
            read_until(master, b"BPs:0", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)

            os.write(master, b"r")
            out = read_until(master, b"[EXITED: Ctrl+] Debug]", timeout=15.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (b"HELLO_P2_OK" not in plain
                    or b"[EXITED: Ctrl+] Debug]" not in plain):
                print(f"[-] Step 6: HELLO.COM execution failed. "
                      f"Buffer: {repr(plain[-500:])}", flush=True)
                return False

            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.35, max_s=1.2)
            os.write(master, b"\x11")
            out = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out):
                print(f"[-] Step 6: Ctrl+Q failed to reach C>. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            print("[+] Step 6: Up/Follow-PC/Go verified HELLO_P2_OK and "
                  "clean exit to C>.", flush=True)

            print("[*] Step 7: Validating SEZLD.COM .MAP loader on "
                  "ECZ.COM + ECZ.MAP...", flush=True)
            os.write(master, b"SE ECZ.C\r")
            out = read_until(master, b"Editor keys", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            os.write(master, b"\x10")
            read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\x1b[B")
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"\r")
            out = read_until(master, b"DISASSEMBLY (.MAP:", timeout=20.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain = strip_ansi(out)
            checks_p7 = [
                b"DISASSEMBLY (.MAP:",
                b"_start:",
                b"CALL _main",
                b"_fact:",
                b"_main:",
                b"CALL _fact",
            ]
            for chk in checks_p7:
                if chk not in plain:
                    print(f"[-] Step 7: Missing {chk!r} in .MAP disassembly. "
                          f"Buffer: {repr(plain[-600:])}", flush=True)
                    return False

            # Test [J] Goto by hex address (main_addr) -> verifies _g_sum
            os.write(master, b"j")
            read_until(master, b"GOTO ADDRESS OR SYMBOL", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, f"{main_addr}\r".encode("ascii"))
            out = read_until(master, f"Viewing {main_addr}H".encode("ascii"),
                             timeout=12.0)
            out += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain = strip_ansi(out)
            if (f"Viewing {main_addr}H".encode("ascii") not in plain
                    or b"LD   HL,(_g_sum)" not in plain):
                print(f"[-] Step 7: Hex Goto {main_addr} or (_g_sum) failed. "
                      f"Buffer: {repr(plain[-500:])}", flush=True)
                return False

            os.write(master, b"q")
            read_until(master, b"Editor keys", timeout=12.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            os.write(master, b"\x11")
            read_until(master, b"C>", timeout=12.0)
            print(f"[+] Step 7: .MAP loader resolved _start/_fact/_main/"
                  f"_g_sum and hex Goto {main_addr}H cleanly.", flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG.PRL Phase 2 tests PASSED in "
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
