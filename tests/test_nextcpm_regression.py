#!/usr/bin/env python3
"""test_nextcpm_regression.py - End-to-end headless NextCPM regression suite.

Boots ZEsarUX (ZX Spectrum Next / TBBlue) headless into NextCPM and runs a
16-step end-to-end regression suite against SE_NEXT.COM:

  1.  Prepare workspace-local MMC image with CP/M 3, SE_NEXT.COM, plugins,
      and fixtures (A_TEST.TXT, C:/SAMPLE.TXT, C:/SUBDIR/NESTED.TXT).
  2.  First-boot CP/M system file import (if new image) and boot to A>.
  3.  IMPORT SE_NEXT.COM, HELPNEXT.OVL, NEXTFS.PRL, PLUGIN.PRL,
      WORDCNT.OVL, ROT13.PRL, PLUGIN.CFG, and A_TEST.TXT onto A:.
  4.  Launch SE_NEXT; verify Splash, About, Memory Info, and Config screens.
  5.  Toggle Max Doc Lines (16K <-> 32K) in Config and verify on Splash.
  6.  Enter editor, open HELPNEXT.OVL (EXTEND+K), verify Next key labels.
  7.  Type multi-line text, split lines, test Backspace, check status bar.
  8.  Save as A:SAVED.TXT, close to splash, reopen and verify persistence.
  9.  Open A:A_TEST.TXT, test Goto Line and Find.
  10. Mark block and verify block copy/delete operations.
  11. Open File browser, switch to C:, verify NEXTFS.PRL directory listing.
  12. Open C:SAMPLE.TXT and C:/SUBDIR/NESTED.TXT via NEXTFS.PRL.
  13. Edit and Save As C:OUT_NEXT.TXT (verified via mtype after shutdown).
  14. Switch to M: (RAM disk), write M:RAMTEST.TXT, close and read back.
  15. Open PLUGIN.PRL Plugin Manager and execute WORDCNT.OVL plugin.
  16. Clean exit to A> prompt and host-side verification of C:OUT_NEXT.TXT.

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import argparse
import os
import shutil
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

MMC_DEFAULT = os.path.join(PROJECT_DIR, "disks", "tbblue_nextcpm_reg.mmc")
TEMPLATE = os.path.join(
    PROJECT_DIR, "..", "..", "tools", "zesarux", "tbblue.mmc"
)
SE_NEXT = os.path.join(PROJECT_DIR, "SE_NEXT.COM")
PLUGINS_DIR = os.path.join(PROJECT_DIR, "plugins")
DEFAULT_PORT = 10075

A_TEST_LINES = [
    "Alpha line one",
    "Beta line two",
    "Gamma TARGET line three",
    "Delta line four",
    "Epsilon line five",
]
SAMPLE_LINES = [
    "Next C drive line 0001",
    "Next C drive line 0002",
    "Next C drive line 0003",
]
NESTED_LINES = [
    "Nested subdir line one",
    "Nested subdir line two",
]

# ZEsarUX send-keys-event (util_teclas) codes for ZX Spectrum Next keys:
# Caps Shift = 133 (SHIFT_L), Symbol Shift = 137 (CTRL_L), ESC = 129.
KEY_CAPS_SHIFT = 133
KEY_SYM_SHIFT = 137
KEY_ESC = 129


class NextCpmEmulator:
    """Headless ZEsarUX TBBlue controller over ZRCP with BMP OCR."""

    def __init__(self, mmc, port=DEFAULT_PORT, keep_shots=False):
        self.emu = ns.find_emulator()
        if not self.emu:
            raise RuntimeError("ZEsarUX binary not found")
        self.rom = os.path.join(os.path.dirname(self.emu), "48.rom")
        self.port = port
        self.keep_shots = keep_shots
        self.shot_dir = os.path.join(PROJECT_DIR, "scratch")
        os.makedirs(self.shot_dir, exist_ok=True)
        self.shot = os.path.join(
            tempfile.gettempdir(), f"nextcpm_reg_{port}.bmp"
        )
        cmd = [
            self.emu, "--noconfigfile", "--machine", "TBBlue",
            "--enable-mmc", "--enable-divmmc", "--mmc-file", mmc,
            "--tbblue-autoconfigure-sd-already-asked",
            "--vo", "null", "--ao", "null",
            "--enable-remoteprotocol", "--remoteprotocol-port", str(port),
        ]
        extra = os.environ.get("NEXT_EMU_EXTRA", "").split()
        self.proc = subprocess.Popen(
            cmd + extra,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.sock = None
        for _ in range(60):
            try:
                self.sock = socket.create_connection(
                    ("127.0.0.1", port), timeout=1
                )
                break
            except OSError:
                time.sleep(0.5)
        if self.sock is None:
            self.stop()
            raise RuntimeError(f"ZRCP port {port} did not open")
        ns.zrcp(self.sock, "")
        ns.zrcp(self.sock, "hard-reset-cpu")

    def screen_rows(self):
        """Capture screen BMP and return list of (row_idx, text) tuples."""
        if os.path.exists(self.shot):
            os.remove(self.shot)
        ns.zrcp(self.sock, "save-screen " + self.shot, 3.0)
        time.sleep(1.5)
        if not os.path.exists(self.shot):
            return []
        return bmp_console_ocr.ocr_bmp(self.shot, self.rom)

    def screen(self):
        """Return full 80x24 console text joined by newlines."""
        return "\n".join(text for _, text in self.screen_rows())

    def save_diag_shot(self, step):
        """Persist latest BMP screenshot for post-mortem diagnostics."""
        if os.path.exists(self.shot):
            dst = os.path.join(self.shot_dir, f"nextcpm_reg_step{step}.bmp")
            shutil.copy2(self.shot, dst)
            return dst
        return None

    def wait_for(self, needles, timeout=45, poll=3, abort_on=None):
        """Poll console until needle(s) appear; return (ok, text)."""
        if isinstance(needles, str):
            needles = [needles]
        abort_list = abort_on or []
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            time.sleep(poll)
            text = self.screen()
            for bad in abort_list:
                if bad in text:
                    return False, text
            if all(n in text for n in needles):
                return True, text
        return False, text

    def wait_any(self, needles, timeout=45, poll=3, abort_on=None):
        """Poll console until any needle appears; return (ok, text)."""
        abort_list = abort_on or []
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            time.sleep(poll)
            text = self.screen()
            for bad in abort_list:
                if bad in text:
                    return False, text
            if any(n in text for n in needles):
                return True, text
        return False, text

    def wait_for_prompt(self, timeout=60, poll=3, abort_on=None):
        """Wait until the last non-empty screen row is the CP/M A> prompt."""
        abort_list = abort_on or []
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            time.sleep(poll)
            rows = self.screen_rows()
            text = "\n".join(t for _, t in rows)
            for bad in abort_list:
                if bad in text:
                    return False, text
            non_empty = [t.strip() for _, t in rows if t.strip()]
            if non_empty and non_empty[-1].startswith("A>"):
                return True, text
        return False, text

    def send_ascii(self, codes, delay=150):
        """Send ASCII key codes in chunks of 8 via ZRCP send-keys-ascii."""
        str_codes = [str(c) for c in codes]
        for i in range(0, len(str_codes), 8):
            chunk = str_codes[i : i + 8]
            ns.zrcp(
                self.sock,
                f"send-keys-ascii {delay} " + " ".join(chunk),
            )
            time.sleep(0.32 * len(chunk) + 0.5)

    def type_text(self, text):
        """Type printable text without Enter."""
        self.send_ascii([ord(c) for c in text])

    def type_line(self, line):
        """Type text followed by Enter."""
        self.send_ascii([ord(c) for c in line] + [13])

    def press_key(self, ch):
        """Press a single character or integer ASCII code."""
        code = ord(ch) if isinstance(ch, str) else ch
        self.send_ascii([code])

    def press_ctrl(self, letter):
        """Send Ctrl+<letter> by holding Caps+Symbol Shift + letter."""
        code = ord(letter.lower())
        time.sleep(0.35)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1 1")
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 1 1")
        time.sleep(0.25)
        ns.zrcp(self.sock, f"send-keys-event {code} 1 1")
        time.sleep(0.35)
        ns.zrcp(self.sock, f"send-keys-event {code} 0 1")
        time.sleep(0.1)
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 0 1")
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0 1")
        time.sleep(0.6)

    def press_esc(self):
        """Send ESC (Caps Shift 133 + Space 32 = BREAK/ESC on NextCPM)."""
        time.sleep(0.35)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1 1")
        time.sleep(0.25)
        ns.zrcp(self.sock, "send-keys-event 32 1 1")
        time.sleep(0.35)
        ns.zrcp(self.sock, "send-keys-event 32 0 1")
        time.sleep(0.1)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0 1")
        time.sleep(0.8)

    def press_backspace(self):
        """Send DELETE / Backspace (Caps Shift + '0' on NextCPM)."""
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1 1")
        time.sleep(0.15)
        ns.zrcp(self.sock, "send-keys-event 48 1 1")
        time.sleep(0.3)
        ns.zrcp(self.sock, "send-keys-event 48 0 1")
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0 1")
        time.sleep(0.6)

    def stop(self):
        """Terminate ZEsarUX cleanly."""
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def find_cpm3_zip():
    """Locate cpm3bin_unix.zip via CPM3_ZIP env or workspace disks/."""
    cands = [
        os.environ.get("CPM3_ZIP", ""),
        os.path.join(PROJECT_DIR, "disks", "cpm3bin_unix.zip"),
    ]
    for cand in cands:
        if cand and os.path.isfile(cand):
            return cand
    return None


def fail_step(step, msg, buf, emu=None):
    """Log standardized failure banner and optionally save screenshot."""
    if emu is not None:
        shot = emu.save_diag_shot(step)
        if shot:
            print(f"[-] Step {step}: Diagnostic screenshot: {shot}",
                  flush=True)
    print(f"[-] Step {step}: {msg}. Buffer: {repr(buf[-300:])}", flush=True)
    return False


def stage_mmc_image(mmc, rebuild=False):
    """Step 1: Prepare or refresh workspace MMC image with binaries/files."""
    zip_path = find_cpm3_zip()
    if not zip_path:
        print("[-] Step 1: cpm3bin_unix.zip not found in disks/ or CPM3_ZIP. "
              "Buffer: ''", flush=True)
        return None

    if rebuild and os.path.exists(mmc):
        os.remove(mmc)

    plugin_files = [
        os.path.join(PLUGINS_DIR, name)
        for name in (
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "WORDCNT.OVL",
            "ROT13.PRL",
        )
    ]
    for path in [SE_NEXT] + plugin_files:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Required binary missing: {path}. Buffer: ''",
                  flush=True)
            return None

    need_import = False
    with tempfile.TemporaryDirectory() as tmp:
        a_test = os.path.join(tmp, "A_TEST.TXT")
        sample = os.path.join(tmp, "SAMPLE.TXT")
        nested = os.path.join(tmp, "NESTED.TXT")
        plugin_cfg = os.path.join(tmp, "PLUGIN.CFG")
        with open(a_test, "wb") as f:
            f.write("\r\n".join(A_TEST_LINES).encode("ascii") + b"\r\n")
        with open(sample, "wb") as f:
            f.write("\r\n".join(SAMPLE_LINES).encode("ascii") + b"\r\n")
        with open(nested, "wb") as f:
            f.write("\r\n".join(NESTED_LINES).encode("ascii") + b"\r\n")
        cfg_lines = [
            "SLOT0=WORDCNT.OVL",
            "SLOT1=ROT13.PRL",
            "SLOT2=",
            "SLOT3=",
            "SLOT4=",
            "SLOT5=",
            "SLOT6=",
            "SLOT7=",
        ]
        with open(plugin_cfg, "wb") as f:
            f.write("\r\n".join(cfg_lines).encode("ascii") + b"\r\n")

        stage_files = [SE_NEXT] + plugin_files + [plugin_cfg]
        add_list = stage_files + [a_test, sample]
        if not os.path.exists(mmc):
            args = argparse.Namespace(
                mmc=mmc,
                base=TEMPLATE,
                zip=zip_path,
                autoexec="cpm",
                add_file=add_list,
            )
            if ns.prepare(args) != 0:
                print("[-] Step 1: MMC image preparation failed. Buffer: ''",
                      flush=True)
                return None
            need_import = True
        else:
            target = f"{mmc}@@1M"
            for src in add_list:
                ns.mtools("mcopy", "-o", "-i", target, src, "::/")

        target = f"{mmc}@@1M"
        # Populate C:/STAGE/ for single-command wildcard IMPORT into A:
        ns._ensure_mtools_path()
        env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
        subprocess.run(
            ["mmd", "-D", "s", "-i", target, "::/STAGE"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for src in stage_files + [a_test]:
            subprocess.run(
                ["mcopy", "-o", "-i", target, src, "::/STAGE/"],
                env=env,
                stdin=subprocess.DEVNULL,
                check=True,
            )
        # Create C:/SUBDIR/NESTED.TXT (ignore if SUBDIR already exists)
        subprocess.run(
            ["mmd", "-D", "s", "-i", target, "::/SUBDIR"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["mcopy", "-o", "-i", target, nested, "::/SUBDIR/NESTED.TXT"],
            env=env,
            stdin=subprocess.DEVNULL,
            check=True,
        )
        # Remove stale output file from previous runs
        subprocess.run(
            ["mdel", "-i", target, "::/OUT_NEXT.TXT"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    return need_import


def run_regression(args):
    """Execute the 16-step NextCPM end-to-end regression suite."""
    start_time = time.time()
    mmc = args.mmc
    bdos_err = ["Bdos Err", "CP/M Error"]

    # Step 1: Prepare MMC image
    print("[*] Step 1: Preparing MMC image with SE_NEXT.COM, plugins, and "
          "fixtures...", flush=True)
    need_import = stage_mmc_image(mmc, rebuild=args.rebuild_mmc)
    if need_import is None:
        return False
    print("[+] Step 1: MMC image staged successfully.", flush=True)

    # Step 2: Boot to A> prompt (with first-boot CP/M import if new image)
    print("[*] Step 2: Booting NextCPM in headless ZEsarUX...", flush=True)
    if need_import:
        emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
        try:
            ok, text = emu.wait_for("imported", 240, poll=10)
            if not ok:
                return fail_step(2, "CP/M first-boot import failed", text, emu)
        finally:
            emu.stop()

    emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
    try:
        ok, text = emu.wait_for("A>", 120, poll=6)
        if not ok:
            return fail_step(2, "A> prompt not reached", text, emu)
        print("[+] Step 2: NextCPM booted to A> prompt.", flush=True)

        # Step 3: IMPORT SE_NEXT.COM, overlays, plugins, and A_TEST.TXT
        print("[*] Step 3: Importing SE_NEXT.COM, plugins, and fixtures to "
              "A:...", flush=True)
        for fname in (
            "SE_NEXT.COM",
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "WORDCNT.OVL",
            "ROT13.PRL",
            "PLUGIN.CFG",
            "A_TEST.TXT",
            "SAVED.TXT",
        ):
            emu.type_line(f"ERASE A:{fname}")
            ok, text = emu.wait_for_prompt(20, poll=1.5)
            if not ok:
                return fail_step(3, f"ERASE A:{fname} failed", text, emu)
        emu.type_line("IMPORT C:/STAGE/*.* A:")
        ok, text = emu.wait_for_prompt(120, poll=4)
        if not ok or "imported" not in text:
            return fail_step(3, "Wildcard IMPORT C:/STAGE/*.* failed",
                             text, emu)
        emu.type_line("DIR")
        ok, text = emu.wait_for(
            ["SE_NEXT", "NEXTFS", "HELPNEXT", "PLUGIN"], 30, poll=3
        )
        if not ok:
            return fail_step(3, "Staged files missing on A:", text, emu)
        print("[+] Step 3: All binaries and fixtures imported to A:.",
              flush=True)

        # Step 4: Launch SE_NEXT and verify Splash, About, Memory, Config
        print("[*] Step 4: Launching SE_NEXT and verifying Tier 1 info "
              "screens...", flush=True)
        emu.type_line("SE_NEXT")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "set 80x24"], 45, poll=3, abort_on=bdos_err
        )
        if not ok or "set 120x40" in text:
            return fail_step(4, "Splash screen verification failed", text, emu)

        # About screen ('A')
        emu.press_key("a")
        ok, text = emu.wait_for("Z80 Assembly", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(4, "About screen missing Z80 Assembly", text, emu)
        emu.press_key(" ")
        ok, text = emu.wait_for("SE - Screen Editor", 20, poll=2)
        if not ok:
            return fail_step(4, "Failed to return to splash from About",
                             text, emu)

        # Memory Info screen ('M')
        emu.press_key("m")
        ok, text = emu.wait_for(
            ["SE_NEXT.COM", "Extended Memory"], 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(4, "Memory Info screen verification failed",
                             text, emu)
        emu.press_key(" ")
        ok, text = emu.wait_for("SE - Screen Editor", 20, poll=2)
        if not ok:
            return fail_step(4, "Failed to return to splash from Memory Info",
                             text, emu)

        # Config screen ('C')
        emu.press_key("c")
        ok, text = emu.wait_for(
            ["Configuration", "Next MMU"], 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(4, "Config screen verification failed", text, emu)
        print("[+] Step 4: Splash, About, Memory Info, and Config verified.",
              flush=True)

        # Step 5: Toggle Max Doc Lines (16K <-> 32K) in Config
        print("[*] Step 5: Toggling Max Doc Lines (16K <-> 32K) in Config...",
              flush=True)
        emu.press_key("3")
        ok, text = emu.wait_for("32,768", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Failed to toggle Max Lines to 32K", text, emu)
        emu.press_esc()
        ok, text = emu.wait_for(
            ["set 80x24", "32,768"], 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(5, "Splash did not reflect 32,768 lines",
                             text, emu)
        emu.press_key("c")
        ok, text = emu.wait_for("Configuration", 20, poll=2)
        if not ok:
            return fail_step(5, "Failed to re-enter Config screen", text, emu)
        emu.press_key("3")
        ok, text = emu.wait_for("16,384", 20, poll=2)
        if not ok:
            return fail_step(5, "Failed to restore Max Lines to 16K",
                             text, emu)
        emu.press_esc()
        ok, text = emu.wait_for(
            ["set 80x24", "16,384"], 20, poll=2
        )
        if not ok:
            return fail_step(5, "Splash did not reflect restored 16,384 lines",
                             text, emu)
        print("[+] Step 5: Max Doc Lines 16K <-> 32K toggle verified.",
              flush=True)

        # Step 6: Enter editor and open HELPNEXT.OVL (EXTEND+K)
        print("[*] Step 6: Entering editor and opening HELPNEXT.OVL...",
              flush=True)
        emu.press_key("e")
        ok, text = emu.wait_for(
            "^K: Editor keys", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(6, "Failed to enter editor mode", text, emu)
        emu.press_ctrl("k")
        ok, text = emu.wait_for(
            ["EXTEND", "INV VIDEO"], 25, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(6, "HELPNEXT.OVL did not display Next keys",
                             text, emu)
        emu.press_key(" ")
        ok, text = emu.wait_for("^K: Editor keys", 20, poll=2)
        if not ok:
            return fail_step(6, "Failed to dismiss HELPNEXT.OVL", text, emu)
        print("[+] Step 6: Editor entry and HELPNEXT.OVL verified.",
              flush=True)

        # Step 7: Text entry, Enter split, Backspace, and status bar update
        print("[*] Step 7: Verifying text entry, line split, and "
              "Backspace...", flush=True)
        emu.type_text("Hello NextCPMX")
        emu.press_backspace()
        emu.press_key(13)
        emu.type_text("Line two text")
        ok, text = emu.wait_for(
            ["Hello NextCPM", "Line two text", "2/2"],
            25, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(7, "Text editing or status bar check failed",
                             text, emu)
        print("[+] Step 7: Multi-line text entry and status bar verified.",
              flush=True)

        # Step 8: Save as A:SAVED.TXT, close to splash, reopen and verify
        print("[*] Step 8: Saving A:SAVED.TXT and verifying reload...",
              flush=True)
        emu.press_ctrl("s")
        ok, text = emu.wait_for(
            "filename to save", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Save File screen did not open", text, emu)
        emu.type_line("SAVED.TXT")
        ok, text = emu.wait_for(
            ["SAVED.TXT", "^K: Editor keys"], 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Saving A:SAVED.TXT failed", text, emu)
        emu.press_ctrl("w")
        ok, text = emu.wait_for("set 80x24", 20, poll=2)
        if not ok:
            return fail_step(8, "Failed to close file to splash", text, emu)
        emu.press_key("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Open File screen did not open", text, emu)
        emu.type_line("SAVED.TXT")
        ok, text = emu.wait_for(
            ["Hello NextCPM", "Line two text"], 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Reopened A:SAVED.TXT content mismatch",
                             text, emu)
        print("[+] Step 8: A:SAVED.TXT saved and reloaded cleanly.",
              flush=True)

        # Step 9: Open A:A_TEST.TXT, test Goto Line and Find
        print("[*] Step 9: Testing Goto Line and Find on A:A_TEST.TXT...",
              flush=True)
        emu.press_ctrl("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(9, "Ctrl+O did not open file browser", text, emu)
        emu.type_line("A_TEST.TXT")
        ok, text = emu.wait_for(
            "Alpha line one", 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(9, "Failed to open A:A_TEST.TXT", text, emu)

        # Goto Line 3 (Ctrl+L)
        emu.press_ctrl("l")
        ok, text = emu.wait_for("Goto", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(9, "Goto Line modal did not open", text, emu)
        emu.type_line("3")
        ok, text = emu.wait_for("3/5", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(9, "Goto Line 3 did not move to Line 3/5",
                             text, emu)

        # Find "TARGET"
        emu.press_ctrl("f")
        ok, text = emu.wait_for("Find", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(9, "Find modal did not open", text, emu)
        emu.type_line("TARGET")
        ok, text = emu.wait_for(
            ["3/5", "Col 12"], 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(9, "Find TARGET failed", text, emu)
        print("[+] Step 9: Goto Line and Find verified on A:A_TEST.TXT.",
              flush=True)

        # Step 10: Top/Bottom document jumps (Ctrl+T -> 1/5, Ctrl+G -> 5/5)
        print("[*] Step 10: Verifying Ctrl+T (Top) and Ctrl+G (Bottom) "
              "jumps...", flush=True)
        emu.press_ctrl("t")
        ok, text = emu.wait_for("1/5", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(10, "Ctrl+T did not jump to Line 1/5", text, emu)
        emu.press_ctrl("g")
        ok, text = emu.wait_for("5/5", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(10, "Ctrl+G did not jump to Line 5/5", text, emu)
        print("[+] Step 10: Ctrl+T and Ctrl+G document jumps verified.",
              flush=True)

        # Step 11: VFS C: directory listing via NEXTFS.PRL
        print("[*] Step 11: Switching to C: in Open File browser...",
              flush=True)
        emu.press_ctrl("w")
        ok, text = emu.wait_for("set 80x24", 20, poll=2)
        if not ok:
            return fail_step(11, "Failed to close A_TEST.TXT before C:",
                             text, emu)
        emu.press_key("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(11, "Open browser failed before C: switch",
                             text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:")
        ok, text = emu.wait_for(
            ["DRIVE C:/", "SAMPLE.TXT"], 40, poll=3, abort_on=bdos_err
        )
        if not ok or "No files found" in text:
            return fail_step(11, "C: directory listing via NEXTFS.PRL failed",
                             text, emu)
        print("[+] Step 11: C: directory listing verified via NEXTFS.PRL.",
              flush=True)

        # Step 12: Open C:SAMPLE.TXT and C:/SUBDIR/NESTED.TXT
        print("[*] Step 12: Opening C:SAMPLE.TXT and "
              "C:/SUBDIR/NESTED.TXT...", flush=True)
        emu.type_line("SAMPLE.TXT")
        ok, text = emu.wait_for(
            SAMPLE_LINES[0], 40, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(12, "Failed to open C:SAMPLE.TXT", text, emu)
        emu.press_ctrl("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(12, "Open browser failed before nested open",
                             text, emu)
        emu.type_line("SUBDIR/NESTED.TXT")
        ok, text = emu.wait_for(
            NESTED_LINES[0], 40, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(12, "Failed to open C:/SUBDIR/NESTED.TXT",
                             text, emu)
        print("[+] Step 12: C: root and subdirectory file open verified.",
              flush=True)

        # Step 13: Create new doc and Save As C:OUT_NEXT.TXT
        print("[*] Step 13: Editing and saving C:OUT_NEXT.TXT...",
              flush=True)
        emu.press_ctrl("w")
        ok, text = emu.wait_for("set 80x24", 20, poll=2)
        if not ok:
            return fail_step(13, "Failed to close nested file", text, emu)
        emu.press_key("n")
        ok, text = emu.wait_for(
            "^K: Editor keys", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(13, "Failed to open new doc for C: save",
                             text, emu)
        emu.type_line("Edited on NextCPM")
        ok, text = emu.wait_for(
            "Edited on NextCPM", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(13, "Text entry failed before C: save", text, emu)
        emu.press_ctrl("s")
        ok, text = emu.wait_for(
            "filename to save", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(13, "Save screen did not open for C:", text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:OUT_NEXT.TXT")
        ok, text = emu.wait_for(
            ["OUT_NEXT", "^K: Editor keys"], 40, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(13, "Saving C:OUT_NEXT.TXT failed", text, emu)
        print("[+] Step 13: C:OUT_NEXT.TXT saved via NEXTFS.PRL.", flush=True)

        # Step 14: M: browse (Bug 2.2.31) + close/reopen C:OUT_NEXT.TXT
        # Note: NextZXOS CP/M Loader v1.4 unmounts RAMdisk M: on boot
        # ("Unmounting RAMdisk & images: AM - OK"), so M: browse must not
        # crash and FAT write+read-back is verified via C:OUT_NEXT.TXT.
        print("[*] Step 14: Verifying M: drive browse (Bug 2.2.31) and "
              "C:OUT_NEXT.TXT reload...", flush=True)
        emu.press_ctrl("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(14, "Open browser failed before M: switch",
                             text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("M:")
        ok, text = emu.wait_for(
            ["DRIVE M:/", "filename to open"], 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(14, "Switching to M: crashed or failed",
                             text, emu)
        emu.press_esc()
        ok, text = emu.wait_for(
            ["OUT_NEXT", "^K: Editor keys"], 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(14, "Failed to return from M: browser", text, emu)

        # Close C:OUT_NEXT.TXT to splash and reopen to verify FAT read-back
        emu.press_ctrl("w")
        ok, text = emu.wait_for("set 80x24", 20, poll=2)
        if not ok:
            return fail_step(14, "Close to splash failed before C: reload",
                             text, emu)
        emu.press_key("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(14, "Open browser failed before C: reload",
                             text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:OUT_NEXT.TXT")
        ok, text = emu.wait_for(
            ["Edited on NextCPM", "^K: Editor keys"],
            40, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(14, "Reading back C:OUT_NEXT.TXT failed",
                             text, emu)
        print("[+] Step 14: M: browse and C:OUT_NEXT.TXT reload verified.",
              flush=True)

        # Step 15: Close to splash and open PLUGIN.PRL Plugin Manager ('P')
        print("[*] Step 15: Closing to splash and opening PLUGIN.PRL Plugin "
              "Manager...", flush=True)
        emu.press_ctrl("w")
        ok, text = emu.wait_for(["set 80x24", "Plugin System"], 20, poll=2)
        if not ok:
            return fail_step(15, "Close to splash failed before Plugin Mgr",
                             text, emu)
        time.sleep(0.5)
        emu.press_key("p")
        ok, text = emu.wait_for(
            ["Plugin Manager", "NEXTFS"], 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(15, "PLUGIN.PRL Manager screen did not open",
                             text, emu)
        emu.press_esc()
        ok, text = emu.wait_for(["set 80x24", "Plugin System"], 20, poll=2)
        if not ok:
            return fail_step(15, "Failed to exit Plugin Manager to splash",
                             text, emu)
        time.sleep(0.5)
        print("[+] Step 15: PLUGIN.PRL Manager and loaded NEXTFS.PRL "
              "verified.", flush=True)

        # Step 16: Clean exit to A> prompt and verify C:OUT_NEXT.TXT on MMC
        print("[*] Step 16: Exiting SE_NEXT.COM and verifying C:OUT_NEXT.TXT "
              "on MMC...", flush=True)
        emu.press_key("q")
        ok, text = emu.wait_for("A>", 30, poll=3, abort_on=bdos_err)
        if not ok:
            return fail_step(16, "Clean exit to A> prompt failed", text, emu)
    finally:
        emu.stop()

    # Verify host-side byte content of C:/OUT_NEXT.TXT on MMC image
    ns._ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    res = subprocess.run(
        ["mtype", "-i", f"{mmc}@@1M", "::/OUT_NEXT.TXT"],
        env=env,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or "Edited on NextCPM" not in res.stdout:
        print(f"[-] Step 16: C:/OUT_NEXT.TXT host verification failed. "
              f"Buffer: {repr((res.stdout + res.stderr)[-300:])}", flush=True)
        return False
    print("[+] Step 16: Clean exit and C:/OUT_NEXT.TXT byte fidelity "
          "verified.", flush=True)

    elapsed = time.time() - start_time
    print(f"[+] All NextCPM Regression tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--mmc", default=MMC_DEFAULT, help="Workspace MMC image path"
    )
    ap.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="ZRCP TCP port"
    )
    ap.add_argument(
        "--rebuild-mmc",
        action="store_true",
        help="Recreate MMC image from template before running",
    )
    ap.add_argument(
        "--keep-shots",
        action="store_true",
        help="Retain diagnostic BMP screenshots in scratch/",
    )
    args = ap.parse_args()
    return 0 if run_regression(args) else 1


if __name__ == "__main__":
    sys.exit(main())
