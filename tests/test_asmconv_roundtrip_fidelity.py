#!/usr/bin/env python3
"""test_asmconv_roundtrip_fidelity.py - ASMCONV Dual-Assembler Roundtrip Suite.

Validates the ASMCONV plugin across two independent Z80 assemblers:
  1. Build verification of se-linux, asmconv.so, z88dk, and RomWBW CP/M 2.2.
  2. Generates canonical Z80 assembly source in z88dk-z80asm dialect.
  3. Assembles original source with z88dk-z80asm into reference binary.
  4. Converts source to Microsoft M80 dialect using ASMCONV in se-linux.
  5. Validates converted M80 source directives (DB, DW, DS) and radices (..H).
  6. Assembles converted source with Microsoft M80 & links with L80 in RomWBW.
  7. Asserts 100% byte fidelity between z88dk and M80/L80 binaries.
  8. Converts source back to z88dk dialect using ASMCONV in se-linux.
  9. Assembles round-trip source with z88dk-z80asm and asserts byte fidelity.
 10. Asserts 100% source text round-trip match against original source.

Part of SE.COM / Multi-Platform Modular Screen Editor Architecture.
"""

import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tty

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SE_BIN = os.path.join(PROJECT_DIR, "se-linux")
SO_PATH = os.path.join(PROJECT_DIR, "plugins", "asmconv.so")
Z88DK_BIN = "/home/ai_user/projects/experiment/src/tools/z88dk/bin/z88dk-z80asm"
TOOLS_ROOT = "/home/ai_user/projects/experiment/tools"
EMU_BIN = os.path.join(TOOLS_ROOT, "rc2014_emu", "rc2014")
ROM_FILE = os.path.join(TOOLS_ROOT, "romwbw_src", "Binary", "RC2014_std.rom")
GOLDEN_IMAGE = os.path.join(
    TOOLS_ROOT, "romwbw_src", "Binary", "hd1k_combo.img"
)
IMG_FILE = os.path.join(PROJECT_DIR, "disks", "hd1k_combo.img")
CPMCP_BIN = os.path.join(TOOLS_ROOT, "romwbw_src", "Tools", "Linux", "cpmcp")
CPMRM_BIN = os.path.join(TOOLS_ROOT, "romwbw_src", "Tools", "Linux", "cpmrm")
M80_BIN = os.path.join(
    TOOLS_ROOT, "romwbw_src", "Tools", "cpm", "bin80", "M80.COM"
)
L80_BIN = os.path.join(
    TOOLS_ROOT, "romwbw_src", "Tools", "cpm", "bin80", "L80.COM"
)

CANONICAL_Z88_SOURCE = (
    "        .Z80\n"
    "        SECTION code\n"
    "        ORG     0x0100\n"
    "CONST   EQU     0x55\n"
    "START:  LD      A, CONST\n"
    "        LD      HL, 0x1234\n"
    "        ADD     A, (HL)\n"
    "        LD      BC, 0x0020\n"
    "        CP      CONST\n"
    "        JR      Z, SKIP\n"
    "        INC     A\n"
    "SKIP:   RET\n"
    "DATA1:  DEFB    0x01, 0x02, 0x03\n"
    "DATA2:  DEFW    0xABCD, 0x1234\n"
    "BUF:    DEFS    4\n"
)


def drain_stream(fd, quiet_timeout=0.3):
    """Reads available bytes from file descriptor until quiet timeout."""
    buf = b""
    end_time = time.time() + quiet_timeout
    while time.time() < end_time:
        r_list, _, _ = select.select([fd], [], [], 0.05)
        if r_list:
            try:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
            except OSError:
                break
    return buf


def run_se_session(temp_dir, path, key_sequence):
    """Runs an interactive se-linux session driving keys via virtual PTY."""
    master, slave = pty.openpty()
    pid = os.fork()
    if pid == 0:
        os.chdir(temp_dir)
        os.close(master)
        for n in (0, 1, 2):
            os.dup2(slave, n)
        os.close(slave)
        os.execl(SE_BIN, "se-linux", path)
    os.close(slave)

    time.sleep(0.3)
    captured = drain_stream(master, 0.4)

    for keys in key_sequence:
        os.write(master, keys)
        time.sleep(0.2)
        captured += drain_stream(master, 0.3)

    try:
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    os.waitpid(pid, 0)
    os.close(master)
    return captured


def wait_for_pattern(master_fd, pattern, timeout=30.0):
    """Reads from emulator PTY until pattern is encountered."""
    buf = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r, _, _ = select.select([master_fd], [], [], 0.1)
        if r:
            try:
                chunk = os.read(master_fd, 1024)
                if not chunk:
                    break
                buf += chunk
                if pattern in buf:
                    return True, buf
            except OSError:
                break
    return False, buf


def run_m80_and_l80_cpm(mac_file_path):
    """Assembles with M80 and links with L80 inside RomWBW RC2014 emulator."""
    cpm_mac = "0:CANON.MAC"
    cpm_com = "0:CANON.COM"
    cpm_rel = "0:CANON.REL"

    # Remove any existing CANON.* files from CP/M disk slice
    for f in (cpm_mac, cpm_com, cpm_rel):
        subprocess.run([CPMRM_BIN, "-f", "wbw_hd1k_0", IMG_FILE, f],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # Copy MAC file to CP/M disk
    subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, mac_file_path,
                    cpm_mac], check=True)

    master, slave = os.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)

    cmd = [EMU_BIN, "-b", "-r", ROM_FILE, "-1", "-S", IMG_FILE]
    proc = subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave,
                            close_fds=True)
    os.close(slave)

    try:
        ok, buf = wait_for_pattern(master, b"Boot [H=Help]:", timeout=15.0)
        if not ok:
            return False, f"Bootloader prompt timed out. Buffer: {repr(buf)}"

        time.sleep(0.3)
        os.write(master, b"c\r")
        ok, buf = wait_for_pattern(master, b"B>", timeout=10.0)
        if not ok:
            return False, f"CP/M drive B> timed out. Buffer: {repr(buf)}"

        time.sleep(0.3)
        os.write(master, b"c:\r")
        ok, buf = wait_for_pattern(master, b"C>", timeout=10.0)
        if not ok:
            return False, f"CP/M drive C> timed out. Buffer: {repr(buf)}"

        drain_stream(master, 0.2)

        # Run M80 assembler
        os.write(master, b"m80 =canon.mac\r")
        ok_m80, out_m80 = wait_for_pattern(master, b"C>", timeout=40.0)
        if not ok_m80 or b"No Fatal error(s)" not in out_m80:
            return False, f"M80 assembly failed. Buffer: {repr(out_m80)}"

        drain_stream(master, 0.2)

        # Run L80 linker
        os.write(master, b"l80 /p:0100,canon,canon/n,/e\r")
        ok_l80, out_l80 = wait_for_pattern(master, b"C>", timeout=45.0)
        if not ok_l80 or b"Bytes Free" not in out_l80:
            return False, f"L80 linking failed. Buffer: {repr(out_l80)}"

        time.sleep(0.5)
        return True, ""
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2.0)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
        os.close(master)


def main():
    start_time = time.time()

    # Step 1: Toolchain and environment verification
    print("[*] Step 1: Verifying toolchain and build artifacts...", flush=True)
    subprocess.run(["make", "-C", PROJECT_DIR, "se-linux", "plugins-linux"],
                   check=True, stdout=subprocess.DEVNULL)
    for p, desc in [
        (SE_BIN, "se-linux binary"),
        (SO_PATH, "plugins/asmconv.so"),
        (Z88DK_BIN, "z88dk-z80asm binary"),
        (EMU_BIN, "rc2014 emulator binary"),
        (ROM_FILE, "RC2014_std.rom file"),
        (M80_BIN, "M80.COM tool"),
        (L80_BIN, "L80.COM tool"),
    ]:
        if not os.path.exists(p):
            print(f"[-] Step 1: Missing {desc} at {p}.", flush=True)
            sys.exit(1)

    # Initialize workspace-isolated disk image if missing
    if not os.path.exists(IMG_FILE):
        os.makedirs(os.path.dirname(IMG_FILE), exist_ok=True)
        subprocess.run(["cp", "--sparse=always", GOLDEN_IMAGE, IMG_FILE],
                       check=True)
        os.chmod(IMG_FILE, 0o644)

    # Ensure M80.COM and L80.COM are present on drive C:
    for cpm_name, host_bin in [("0:M80.COM", M80_BIN), ("0:L80.COM", L80_BIN)]:
        subprocess.run([CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, host_bin,
                        cpm_name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    print("[+] Step 1: All toolchains, emulators, and disk images verified.",
          flush=True)

    # Step 2: Prepare canonical test assembly source in isolated workspace
    print("[*] Step 2: Generating canonical test assembly source...",
          flush=True)
    tmp_dir = tempfile.mkdtemp(prefix="se_asmconv_roundtrip_")
    try:
        shutil.copy(SO_PATH, os.path.join(tmp_dir, "asmconv.so"))
        with open(os.path.join(tmp_dir, "PLUGIN.CFG"), "w") as f:
            f.write("SLOT0=asmconv.so\n")

        z88_src_path = os.path.join(tmp_dir, "test.asm")
        with open(z88_src_path, "w") as f:
            f.write(CANONICAL_Z88_SOURCE)
        print("[+] Step 2: Canonical source written (z88dk dialect).",
              flush=True)

        # Step 3: Assemble original source with z88dk-z80asm
        print("[*] Step 3: Assembling reference binary with z88dk-z80asm...",
              flush=True)
        z88_bin_path = os.path.join(tmp_dir, "ref_z88.bin")
        cmd_z88 = [Z88DK_BIN, "-b", f"-o={z88_bin_path}", z88_src_path]
        res_z88 = subprocess.run(cmd_z88, capture_output=True, text=True)
        if res_z88.returncode != 0:
            print(f"[-] Step 3: z88dk assembly failed: {res_z88.stderr}",
                  flush=True)
            sys.exit(1)
        cand_bin = z88_bin_path
        if not os.path.exists(cand_bin) or os.path.getsize(cand_bin) == 0:
            code_bin = os.path.join(tmp_dir, "ref_z88_code.bin")
            if os.path.exists(code_bin):
                cand_bin = code_bin
        with open(cand_bin, "rb") as f:
            ref_bin = f.read()
        if len(ref_bin) == 0:
            print("[-] Step 3: z88dk produced empty binary.", flush=True)
            sys.exit(1)
        print(f"[+] Step 3: Reference binary assembled ({len(ref_bin)} B): "
              f"{ref_bin.hex()}.", flush=True)

        # Step 4: Convert source to Microsoft M80 dialect using ASMCONV
        print("[*] Step 4: Converting source to M80 dialect via ASMCONV...",
              flush=True)
        run_se_session(tmp_dir, z88_src_path, [
            b"\x10",  # Ctrl+P (Plugin Palette)
            b"\r",    # Enter (Execute ASMCONV)
            b"1",     # Option [1]: Convert Entire Source to Microsoft M80
            b"\r",    # Enter: Clear top completion modal
            b"\x1b",  # ESC: Exit dialect main modal
            b"\x13",  # Ctrl+S (Save Document)
            b"\r",    # Enter (Confirm file path)
            b"y",     # 'y' (Confirm overwrite)
            b"\x11",  # Ctrl+Q (Quit SE)
        ])
        with open(z88_src_path, "r") as f:
            m80_source = f.read()
        print("[+] Step 4: Source converted to M80 dialect.", flush=True)

        # Step 5: Validate converted M80 source syntax
        print("[*] Step 5: Validating converted M80 syntax...", flush=True)
        if "DB" not in m80_source or "DW" not in m80_source:
            print(f"[-] Step 5: Missing DB/DW in M80 source: {m80_source}",
                  flush=True)
            sys.exit(1)
        if "CSEG" not in m80_source or "ORG     0100H" not in m80_source:
            print(f"[-] Step 5: Missing CSEG/ORG in M80 source: {m80_source}",
                  flush=True)
            sys.exit(1)
        if "CONST   EQU     55H" not in m80_source:
            print(f"[-] Step 5: Missing EQU in M80 source: {m80_source}",
                  flush=True)
            sys.exit(1)
        if "SECTION" in m80_source or "DEFB" in m80_source:
            print(f"[-] Step 5: Leftover z88dk tokens in M80: {m80_source}",
                  flush=True)
            sys.exit(1)
        if "0x1234" in m80_source or "1234H" not in m80_source:
            print(f"[-] Step 5: Radix conversion failed in M80: {m80_source}",
                  flush=True)
            sys.exit(1)
        print("[+] Step 5: Converted M80 syntax verified successfully.",
              flush=True)

        # Step 6: Assemble converted source with M80/L80 in RomWBW
        print("[*] Step 6: Assembling and linking with M80 & L80 in RomWBW...",
              flush=True)
        m80_mac_path = os.path.join(tmp_dir, "test_m80.mac")
        with open(m80_mac_path, "wb") as f:
            f.write(m80_source.replace("\n", "\r\n").encode("latin1"))

        ok_cpm, err_cpm = run_m80_and_l80_cpm(m80_mac_path)
        if not ok_cpm:
            print(f"[-] Step 6: RomWBW execution error: {err_cpm}", flush=True)
            sys.exit(1)

        m80_com_path = os.path.join(tmp_dir, "canon_m80.com")
        res_extract = subprocess.run(
            [CPMCP_BIN, "-f", "wbw_hd1k_0", IMG_FILE, "0:CANON.COM",
             m80_com_path],
            capture_output=True, text=True
        )
        if res_extract.returncode != 0 or not os.path.exists(m80_com_path):
            print(f"[-] Step 6: Failed to extract CANON.COM from CP/M disk. "
                  f"Error: {res_extract.stderr}", flush=True)
            sys.exit(1)
        with open(m80_com_path, "rb") as f:
            m80_com_data = f.read()
        init_len = len(ref_bin) - 4  # Exclude uninitialized DEFS/DS space
        if m80_com_data[:init_len] == ref_bin[:init_len]:
            m80_payload = m80_com_data[:len(ref_bin)]
        elif (len(m80_com_data) >= 256 + init_len and
              m80_com_data[256:256 + init_len] == ref_bin[:init_len]):
            m80_payload = m80_com_data[256:256 + len(ref_bin)]
        else:
            m80_payload = m80_com_data[:len(ref_bin)]
        print(f"[+] Step 6: M80 & L80 assembled binary extracted "
              f"({len(m80_payload)} B): {m80_payload.hex()}.", flush=True)

        # Step 7: Assert 100% byte fidelity between Assembler 1 and 2
        print("[*] Step 7: Verifying dual-assembler binary byte fidelity...",
              flush=True)
        if m80_payload[:init_len] != ref_bin[:init_len]:
            print(f"[-] Step 7: Binary mismatch between z88dk and M80!\n"
                  f"    z88dk: {ref_bin[:init_len].hex()}\n"
                  f"    M80:   {m80_payload[:init_len].hex()}", flush=True)
            sys.exit(1)
        print("[+] Step 7: 100% byte fidelity verified between z88dk and M80 "
              f"({init_len} initialized code & data bytes).", flush=True)

        # Step 8: Convert M80 source back to z88dk dialect using ASMCONV
        print("[*] Step 8: Converting M80 back to z88dk via ASMCONV...",
              flush=True)
        run_se_session(tmp_dir, z88_src_path, [
            b"\x10",  # Ctrl+P (Plugin Palette)
            b"\r",    # Enter (Execute ASMCONV)
            b"2",     # Option [2]: Convert Entire Source to z88dk-z80asm
            b"\r",    # Enter: Clear top completion modal
            b"\x1b",  # ESC: Exit dialect main modal
            b"\x13",  # Ctrl+S (Save Document)
            b"\r",    # Enter (Confirm file path)
            b"y",     # 'y' (Confirm overwrite)
            b"\x11",  # Ctrl+Q (Quit SE)
        ])
        with open(z88_src_path, "r") as f:
            roundtrip_source = f.read()
        print("[+] Step 8: Source converted back to z88dk dialect.",
              flush=True)

        # Step 9: Assemble round-trip source and assert byte fidelity
        print("[*] Step 9: Re-assembling round-trip source with z88dk...",
              flush=True)
        roundtrip_bin_path = os.path.join(tmp_dir, "roundtrip.bin")
        cmd_rnd = [Z88DK_BIN, "-b", f"-o={roundtrip_bin_path}", z88_src_path]
        res_rnd = subprocess.run(cmd_rnd, capture_output=True, text=True)
        if res_rnd.returncode != 0:
            print(f"[-] Step 9: Round-trip z88dk assembly failed: "
                  f"{res_rnd.stderr}", flush=True)
            sys.exit(1)
        cand_rnd = roundtrip_bin_path
        if not os.path.exists(cand_rnd) or os.path.getsize(cand_rnd) == 0:
            rnd_code = os.path.join(tmp_dir, "roundtrip_code.bin")
            if os.path.exists(rnd_code):
                cand_rnd = rnd_code
        with open(cand_rnd, "rb") as f:
            roundtrip_bin = f.read()
        if roundtrip_bin != ref_bin:
            print(f"[-] Step 9: Round-trip binary mismatch with original!\n"
                  f"    ref: {ref_bin.hex()}\n"
                  f"    rnd: {roundtrip_bin.hex()}", flush=True)
            sys.exit(1)
        print("[+] Step 9: Round-trip binary matches reference 100% "
              "byte-for-byte.", flush=True)

        # Step 10: Assert 100% source text round-trip match
        print("[*] Step 10: Verifying source text round-trip match...",
              flush=True)
        if roundtrip_source != CANONICAL_Z88_SOURCE:
            print(f"[-] Step 10: Source round-trip text mismatch!\n"
                  f"Expected:\n{CANONICAL_Z88_SOURCE}\n"
                  f"Got:\n{roundtrip_source}", flush=True)
            sys.exit(1)
        print("[+] Step 10: Source text matches original 100% identically.",
              flush=True)

    finally:
        shutil.rmtree(tmp_dir)

    elapsed = time.time() - start_time
    print(f"[+] All ASMCONV Roundtrip Fidelity tests PASSED in {elapsed:.2f}s!",
          flush=True)


if __name__ == "__main__":
    main()
