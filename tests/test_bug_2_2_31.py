#!/usr/bin/env python3
"""
test_bug_2_2_31.py - Regression test for Bug 2.2.31:
Opening NextOS M: drive (RAM disk) crashes with BDOS "Invalid drive" error
in SE_NEXT.COM due to double decrement between CTDU_HAVE_DRV and
NEXTCPM_CLASSIFY_DRIVE.

Verifies:
1. SE_NEXT.COM and SE.COM assemble cleanly and export required symbols.
2. Binary opcode order at CTDU_HAVE_DRV calls NEXTCPM_CLASSIFY_DRIVE before
   DEC A (0x3D), eliminating the double decrement.
3. Direct Z80 execution of NEXTCPM_CLASSIFY_DRIVE and
   CHECK_TARGET_DRIVE_UNAVAILABLE from SE_NEXT.COM correctly classifies M:
   (13, 'M', 'm'), C: (3), D: (4) as NextZXOS native drives and A: (1),
   B: (2), L: (12) as non-native.
4. SE.COM byte-for-byte invariance and CCP headroom pass on both binaries.
"""

import os
import struct
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)


def parse_symbols(map_path):
    symbols = {}
    with open(map_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if (
                len(parts) >= 3
                and parts[1] == "="
                and parts[2].startswith("$")
            ):
                try:
                    symbols[parts[0]] = int(parts[2][1:], 16)
                except ValueError:
                    pass
    return symbols


class MiniZ80:
    """Minimal Z80 executor for auditing compiled SE_NEXT.COM routines."""

    def __init__(self, code_bytes, load_addr=0x0100):
        self.mem = bytearray(65536)
        self.mem[load_addr : load_addr + len(code_bytes)] = code_bytes
        self.a = 0
        self.f_z = False
        self.f_c = False
        self.b = 0
        self.c = 0
        self.d = 0
        self.e = 0
        self.h = 0
        self.l = 0
        self.sp = 0xF000
        self.pc = 0

    def push16(self, val):
        self.sp = (self.sp - 2) & 0xFFFF
        self.mem[self.sp] = val & 0xFF
        self.mem[(self.sp + 1) & 0xFFFF] = (val >> 8) & 0xFF

    def pop16(self):
        lo = self.mem[self.sp]
        hi = self.mem[(self.sp + 1) & 0xFFFF]
        self.sp = (self.sp + 2) & 0xFFFF
        return (hi << 8) | lo

    def read16(self, addr):
        return self.mem[addr] | (self.mem[(addr + 1) & 0xFFFF] << 8)

    def write16(self, addr, val):
        self.mem[addr] = val & 0xFF
        self.mem[(addr + 1) & 0xFFFF] = (val >> 8) & 0xFF

    def pack_f(self):
        return (0x40 if self.f_z else 0) | (0x01 if self.f_c else 0)

    def unpack_f(self, val):
        self.f_z = bool(val & 0x40)
        self.f_c = bool(val & 0x01)

    def call(self, entry_addr, a_in, max_steps=500):
        sentinel = 0xFFFE
        self.a = a_in & 0xFF
        self.f_z = False
        self.f_c = False
        self.sp = 0xF000
        self.push16(sentinel)
        self.pc = entry_addr

        for _ in range(max_steps):
            if self.pc == sentinel:
                return self.a, self.f_c
            op = self.mem[self.pc]
            self.pc = (self.pc + 1) & 0xFFFF

            if op == 0xC5:  # PUSH BC
                self.push16((self.b << 8) | self.c)
            elif op == 0xD5:  # PUSH DE
                self.push16((self.d << 8) | self.e)
            elif op == 0xE5:  # PUSH HL
                self.push16((self.h << 8) | self.l)
            elif op == 0xF5:  # PUSH AF
                self.push16((self.a << 8) | self.pack_f())
            elif op == 0xC1:  # POP BC
                v = self.pop16()
                self.b, self.c = (v >> 8) & 0xFF, v & 0xFF
            elif op == 0xD1:  # POP DE
                v = self.pop16()
                self.d, self.e = (v >> 8) & 0xFF, v & 0xFF
            elif op == 0xE1:  # POP HL
                v = self.pop16()
                self.h, self.l = (v >> 8) & 0xFF, v & 0xFF
            elif op == 0xF1:  # POP AF
                v = self.pop16()
                self.a = (v >> 8) & 0xFF
                self.unpack_f(v & 0xFF)
            elif op == 0xB7:  # OR A
                self.f_z = self.a == 0
                self.f_c = False
            elif op == 0xB5:  # OR L
                self.a |= self.l
                self.f_z = self.a == 0
                self.f_c = False
            elif op in (0x18, 0x20, 0x28, 0x30, 0x38):  # JR cc, e
                disp = self.mem[self.pc]
                self.pc = (self.pc + 1) & 0xFFFF
                if disp >= 0x80:
                    disp -= 0x100
                take = (
                    op == 0x18
                    or (op == 0x20 and not self.f_z)
                    or (op == 0x28 and self.f_z)
                    or (op == 0x30 and not self.f_c)
                    or (op == 0x38 and self.f_c)
                )
                if take:
                    self.pc = (self.pc + disp) & 0xFFFF
            elif op == 0x3A:  # LD A, (nn)
                addr = self.read16(self.pc)
                self.pc = (self.pc + 2) & 0xFFFF
                self.a = self.mem[addr]
            elif op == 0x2A:  # LD HL, (nn)
                addr = self.read16(self.pc)
                self.pc = (self.pc + 2) & 0xFFFF
                v = self.read16(addr)
                self.h, self.l = (v >> 8) & 0xFF, v & 0xFF
            elif op == 0x7E:  # LD A, (HL)
                self.a = self.mem[(self.h << 8) | self.l]
            elif op == 0x79:  # LD A, C
                self.a = self.c
            elif op == 0x7C:  # LD A, H
                self.a = self.h
            elif op == 0x47:  # LD B, A
                self.b = self.a
            elif op == 0x4F:  # LD C, A
                self.c = self.a
            elif op == 0x59:  # LD E, C
                self.e = self.c
            elif op == 0x16:  # LD D, n
                self.d = self.mem[self.pc]
                self.pc = (self.pc + 1) & 0xFFFF
            elif op == 0x3C:  # INC A
                self.a = (self.a + 1) & 0xFF
                self.f_z = self.a == 0
            elif op == 0x3D:  # DEC A
                self.a = (self.a - 1) & 0xFF
                self.f_z = self.a == 0
            elif op == 0xFE:  # CP n
                n = self.mem[self.pc]
                self.pc = (self.pc + 1) & 0xFFFF
                self.f_z = self.a == n
                self.f_c = self.a < n
            elif op == 0xB8:  # CP B
                self.f_z = self.a == self.b
                self.f_c = self.a < self.b
            elif op == 0xD6:  # SUB n
                n = self.mem[self.pc]
                self.pc = (self.pc + 1) & 0xFFFF
                self.f_c = self.a < n
                self.a = (self.a - n) & 0xFF
                self.f_z = self.a == 0
            elif op == 0x19:  # ADD HL, DE
                hl = (self.h << 8) | self.l
                de = (self.d << 8) | self.e
                res = hl + de
                self.f_c = res > 0xFFFF
                self.h, self.l = (res >> 8) & 0xFF, res & 0xFF
            elif op == 0x37:  # SCF
                self.f_c = True
            elif op == 0xCD:  # CALL nn
                addr = self.read16(self.pc)
                self.pc = (self.pc + 2) & 0xFFFF
                self.push16(self.pc)
                self.pc = addr
            elif op == 0xC9:  # RET
                self.pc = self.pop16()
            else:
                raise RuntimeError(
                    f"Unsupported opcode 0x{op:02X} at 0x{self.pc - 1:04X}"
                )

        raise RuntimeError(f"Execution exceeded {max_steps} steps")


def main():
    start_time = time.time()

    # Step 1: Assemble SE_NEXT.COM and verify required symbols
    print("[*] Step 1: Building SE_NEXT.COM and checking map symbols...",
          flush=True)
    res = subprocess.run(
        ["make", "-B", "SE_NEXT.COM"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        print(f"[-] Step 1: make SE_NEXT.COM failed. "
              f"Buffer: {repr(res.stderr[-300:])}", flush=True)
        return False

    bin_path = os.path.join(PROJECT_DIR, "SE_NEXT.COM")
    map_path = os.path.join(PROJECT_DIR, "SE_NEXT.map")
    symbols = parse_symbols(map_path)

    needed = [
        "CHECK_TARGET_DRIVE_UNAVAILABLE",
        "CTDU_HAVE_DRV",
        "CTDU_NOT_NEXT",
        "NEXTCPM_CLASSIFY_DRIVE",
        "RAMDRIVE_DRIVE_NUM",
        "RAMDRIVE_IS_HIBERNATED",
        "CFG_RAMDRIVE_FLAG",
    ]
    missing = [s for s in needed if s not in symbols]
    if missing:
        print(f"[-] Step 1: Missing symbols in SE_NEXT.map: {missing}.",
              flush=True)
        return False
    print("[+] Step 1: SE_NEXT.COM assembled and required symbols exported.",
          flush=True)

    # Step 2: Verify opcode order at CTDU_HAVE_DRV (no DEC A before CALL)
    print("[*] Step 2: Auditing CTDU_HAVE_DRV binary instruction order...",
          flush=True)
    with open(bin_path, "rb") as f:
        code = f.read()

    ctdu_off = symbols["CTDU_HAVE_DRV"] - 0x0100
    not_next_off = symbols["CTDU_NOT_NEXT"] - 0x0100
    block = code[ctdu_off : not_next_off + 2]

    # Expected: F5 (PUSH AF), CD lo hi (CALL NEXTCPM_CLASSIFY_DRIVE)
    expected_call = struct.pack(
        "<BBH", 0xF5, 0xCD, symbols["NEXTCPM_CLASSIFY_DRIVE"]
    )
    if not block.startswith(expected_call):
        print(f"[-] Step 2: CTDU_HAVE_DRV does not begin with PUSH AF + "
              f"CALL NEXTCPM_CLASSIFY_DRIVE. Buffer: {repr(block.hex())}",
              flush=True)
        return False

    # DEC A (0x3D) must follow POP AF (0xF1) at CTDU_NOT_NEXT
    after_not_next = code[not_next_off : not_next_off + 2]
    if after_not_next != b"\xF1\x3D":
        print(f"[-] Step 2: Expected POP AF + DEC A at CTDU_NOT_NEXT. "
              f"Buffer: {repr(after_not_next.hex())}", flush=True)
        return False
    print("[+] Step 2: CTDU_HAVE_DRV passes 1-based drive before DEC A.",
          flush=True)

    # Step 3: Execute NEXTCPM_CLASSIFY_DRIVE & CHECK_TARGET_DRIVE_UNAVAILABLE
    print("[*] Step 3: Executing drive classification for A:-M: drives...",
          flush=True)
    cpu = MiniZ80(code)

    classify_cases = [
        (1, False, None, "A: (1-based)"),
        (2, False, None, "B: (1-based)"),
        (3, True, 2, "C: (1-based)"),
        (4, True, 3, "D: (1-based)"),
        (12, False, None, "L: (1-based)"),
        (13, True, 12, "M: (1-based)"),
        (ord("M"), True, 12, "'M' (uppercase)"),
        (ord("m"), True, 12, "'m' (lowercase)"),
        (ord("C"), True, 2, "'C' (uppercase)"),
    ]
    ncd_addr = symbols["NEXTCPM_CLASSIFY_DRIVE"]
    for val, exp_carry, exp_idx, label in classify_cases:
        out_a, out_c = cpu.call(ncd_addr, val)
        if out_c != exp_carry or (exp_idx is not None and out_a != exp_idx):
            print(f"[-] Step 3: NEXTCPM_CLASSIFY_DRIVE({label}) returned "
                  f"(A={out_a}, C={out_c}), expected "
                  f"(A={exp_idx}, C={exp_carry}).", flush=True)
            return False

    # Configure simulated hibernated RAM drive on index 12 (M:) to verify
    # CHECK_TARGET_DRIVE_UNAVAILABLE short-circuits M: (13) via
    # NEXTCPM_CLASSIFY_DRIVE to CTDU_SAFE (Carry=0), while blocking non-native
    # drive index 11 (L:, 1-based 12) when hibernated.
    ctdu_addr = symbols["CHECK_TARGET_DRIVE_UNAVAILABLE"]
    cpu.mem[symbols["RAMDRIVE_DRIVE_NUM"]] = 12
    cpu.mem[symbols["RAMDRIVE_IS_HIBERNATED"]] = 1
    cpu.mem[symbols["CFG_RAMDRIVE_FLAG"]] = 0

    out_a, out_c = cpu.call(ctdu_addr, 13)  # M: (1-based)
    if out_c or out_a != 13:
        print(f"[-] Step 3: CHECK_TARGET_DRIVE_UNAVAILABLE(M:=13) failed: "
              f"A={out_a}, Carry={out_c} (expected A=13, Carry=0).",
              flush=True)
        return False

    # Verify non-native drive L: (1-based 12 -> 0-based 11) still hits check
    cpu.mem[symbols["RAMDRIVE_DRIVE_NUM"]] = 11
    out_a, out_c = cpu.call(ctdu_addr, 12)  # L: (1-based)
    if not out_c or out_a != 12:
        print(f"[-] Step 3: CHECK_TARGET_DRIVE_UNAVAILABLE(L:=12) failed: "
              f"A={out_a}, Carry={out_c} (expected A=12, Carry=1).",
              flush=True)
        return False

    print("[+] Step 3: M:, C:, D: classified as native; no double decrement.",
          flush=True)

    # Step 4: Verify SE.COM invariance and CCP headroom
    print("[*] Step 4: Verifying SE.COM invariance and CCP headroom...",
          flush=True)
    res_se = subprocess.run(
        ["git", "diff", "--exit-code", "SE.COM"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    if res_se.returncode != 0:
        print(f"[-] Step 4: SE.COM binary invariance violated. "
              f"Buffer: {repr(res_se.stdout[-300:])}", flush=True)
        return False

    for target in ("SE_NEXT.COM", "SE.COM"):
        res_ccp = subprocess.run(
            [sys.executable, os.path.join(PROJECT_DIR, "check_ccp.py"),
             os.path.join(PROJECT_DIR, target)],
            cwd=PROJECT_DIR,
            capture_output=True,
            text=True,
        )
        if res_ccp.returncode != 0:
            print(f"[-] Step 4: check_ccp.py failed for {target}. "
                  f"Buffer: {repr(res_ccp.stdout[-300:])}", flush=True)
            return False

    print("[+] Step 4: SE.COM invariance and CCP headroom verified.",
          flush=True)

    elapsed = time.time() - start_time
    print(f"[+] All Bug 2.2.31 regression tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
