#!/usr/bin/env python3
"""test_next_cpm_open_c_drive.py - Open a NextZXOS C: file in SE_NEXT.COM.

Boots the ZEsarUX ZX Spectrum Next emulator headless into NextCPM and
verifies that SE_NEXT.COM can open a text file that lives on the NextZXOS
C: drive (FAT SD card) through the NEXTFS.PRL VFS plugin:

  1. Prepare a workspace-local MMC image (disks/tbblue_open_c.mmc) with the
     CP/M 3 system files, SE_NEXT.COM, NEXTFS.PRL and C:/SAMPLE.TXT.
  2. First boot: CP/M imports its system files (creates drive A:).
  3. Second boot: reach the A> prompt.
  4. IMPORT SE_NEXT.COM and NEXTFS.PRL into A:.
  5. Run "SE_NEXT C:SAMPLE.TXT" and verify the file text is displayed.

The screen is read as text with tools/bmp_console_ocr.py.

Requires: mtools, the bundled ZEsarUX and the Digital Research CP/M 3
files (cpm3bin_unix.zip) in disks/ or the CPM3_ZIP environment variable.

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))
import bmp_console_ocr  # noqa: E402
import next_cpm_setup as ns  # noqa: E402

MMC = os.path.join(PROJECT_DIR, "disks", "tbblue_open_c.mmc")
TEMPLATE = os.path.join(PROJECT_DIR, "..", "..", "tools", "zesarux",
                        "tbblue.mmc")
SE_NEXT = os.path.join(PROJECT_DIR, "SE_NEXT.COM")
NEXTFS = os.path.join(PROJECT_DIR, "plugins", "NEXTFS.PRL")
SAMPLE_LINES = [f"Next C drive line {i:04d}" for i in range(1, 4)]
PORT = 10070


class Emu:
    """Headless ZEsarUX TBBlue instance controlled over ZRCP."""

    def __init__(self, mmc):
        self.emu = ns.find_emulator()
        self.shot = os.path.join(tempfile.gettempdir(), "next_open_c.bmp")
        self.proc = subprocess.Popen(
            [self.emu, "--noconfigfile", "--machine", "TBBlue",
             "--enable-mmc", "--enable-divmmc", "--mmc-file", mmc,
             "--tbblue-autoconfigure-sd-already-asked", "--vo", "null",
             "--ao", "null", "--enable-remoteprotocol",
             "--remoteprotocol-port", str(PORT)]
            + os.environ.get("NEXT_EMU_EXTRA", "").split(),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.sock = None
        for _ in range(60):
            try:
                self.sock = socket.create_connection(
                    ("127.0.0.1", PORT), timeout=1)
                break
            except OSError:
                time.sleep(0.5)
        if self.sock is None:
            self.stop()
            raise RuntimeError("ZRCP port did not open")
        ns.zrcp(self.sock, "")
        ns.zrcp(self.sock, "hard-reset-cpu")

    def screen(self):
        """Return the console text (all rows joined by newlines)."""
        if os.path.exists(self.shot):
            os.remove(self.shot)
        ns.zrcp(self.sock, "save-screen " + self.shot, 3.0)
        time.sleep(2)
        rom = os.path.join(os.path.dirname(self.emu), "48.rom")
        rows = bmp_console_ocr.ocr_bmp(self.shot, rom)
        return "\n".join(text for _, text in rows)

    def wait_for(self, needle, timeout, poll=10):
        """Poll the console until needle appears; return (found, text)."""
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            time.sleep(poll)
            text = self.screen()
            if needle in text:
                return True, text
        return False, text

    def type(self, line):
        ns.type_line(self.sock, line)

    def stop(self):
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def find_zip():
    """Locate cpm3bin_unix.zip (env CPM3_ZIP, disks/ or scratch/)."""
    cands = [os.environ.get("CPM3_ZIP", ""),
             os.path.join(PROJECT_DIR, "disks", "cpm3bin_unix.zip")]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def fail(step, msg, buf):
    print(f"[-] Step {step}: {msg}. Buffer: {buf[-300:]!r}", flush=True)
    return False


def run_test():
    zip_path = find_zip()
    if not zip_path:
        print("[-] Step 0: cpm3bin_unix.zip not found. Download it from "
              "http://www.cpm.z80.de/download/cpm3bin_unix.zip into "
              "disks/ or set CPM3_ZIP. Buffer: ''", flush=True)
        return False

    print("[*] Step 1: Preparing MMC image with CP/M files, SE_NEXT.COM, "
          "NEXTFS.PRL and C:/SAMPLE.TXT...", flush=True)
    need_import = False
    with tempfile.TemporaryDirectory() as tmp:
        sample = os.path.join(tmp, "SAMPLE.TXT")
        with open(sample, "wb") as f:
            f.write("\r\n".join(SAMPLE_LINES).encode("ascii") + b"\r\n")
        if not os.path.exists(MMC):
            args = argparse.Namespace(
                mmc=MMC, base=TEMPLATE, zip=zip_path, autoexec="cpm",
                add_file=[SE_NEXT, NEXTFS, sample])
            if ns.prepare(args) != 0:
                return fail(1, "image preparation failed", "")
            need_import = True
        else:
            target = f"{MMC}@@1M"
            ns.mtools("mcopy", "-o", "-i", target, SE_NEXT, "::/")
            ns.mtools("mcopy", "-o", "-i", target, NEXTFS, "::/")
            ns.mtools("mcopy", "-o", "-i", target, sample, "::/")
    print("[+] Step 1: MMC image prepared.", flush=True)

    if need_import:
        print("[*] Step 2: First boot - CP/M system file import...",
              flush=True)
        emu = Emu(MMC)
        try:
            ok, text = emu.wait_for("imported", 240)
            if not ok:
                return fail(2, "CP/M import did not complete", text)
        finally:
            emu.stop()
        print("[+] Step 2: CP/M system files imported (drive A: created).",
              flush=True)
    else:
        print("[+] Step 2: CP/M system files already present on MMC image.",
              flush=True)

    print("[*] Step 3: Second boot - reach the A> prompt...", flush=True)
    emu = Emu(MMC)
    try:
        ok, text = emu.wait_for("A>", 120)
        if not ok:
            return fail(3, "A> prompt not reached", text)
        print("[+] Step 3: A> prompt reached.", flush=True)

        print("[*] Step 4: IMPORT SE_NEXT.COM and NEXTFS.PRL into A:...",
              flush=True)
        emu.type("ERASE A:SE_NEXT.COM")
        time.sleep(2)
        emu.type("ERASE A:NEXTFS.PRL")
        time.sleep(2)
        emu.type("IMPORT C:/SE_NEXT.COM A:")
        ok, text = emu.wait_for("A>", 60)
        if not ok:
            return fail(4, "IMPORT SE_NEXT.COM failed", text)
        emu.type("IMPORT C:/NEXTFS.PRL A:")
        ok, text = emu.wait_for("A>", 60)
        if not ok:
            return fail(4, "IMPORT NEXTFS.PRL failed", text)
        emu.type("DIR")
        ok, text = emu.wait_for("A>", 30)
        if "SE_NEXT" not in text or "NEXTFS" not in text:
            return fail(4, "files missing from A: after IMPORT", text)
        print("[+] Step 4: SE_NEXT.COM and NEXTFS.PRL present on A:.",
              flush=True)

        print("[*] Step 5: Opening C:SAMPLE.TXT with SE_NEXT...",
              flush=True)
        emu.type("SE_NEXT C:SAMPLE.TXT")
        ok, text = emu.wait_for(SAMPLE_LINES[0], 60, poll=5)
        if not ok:
            if "not found" in text:
                return fail(5, "SE_NEXT reported a missing file or plugin",
                            text)
            return fail(5, "file text not displayed by the editor", text)
        print("[+] Step 5: SE_NEXT displayed the C: drive file text.",
              flush=True)
    finally:
        emu.stop()
    return True


def main():
    start = time.time()
    if not run_test():
        return 1
    print(f"[+] All Next C: drive open tests PASSED in "
          f"{time.time() - start:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
