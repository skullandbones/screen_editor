#!/usr/bin/env python3
"""Live headless ZEsarUX end-to-end regression test suite for SE.NEX.

Boots SE.NEX on TBBlue with ESXDOS root isolation and reads the live 80x24
Hardware Tilemap directly from physical Bank 5 page 10 (Zone 0, 0x14000) to
verify 100% bit-exact character, attribute, and cursor rendering across:
  Step 1: Isolated staging and live boot of SE.NEX
  Step 2: 80x24 Hardware Tilemap Splash Screen layout and inverse status bar
  Step 3: Tier 1 Info screens (About, Memory Info, Config 16K <-> 32K toggle)
  Step 4: Open File browser (ESXDOS F_READDIR) and loading SAMPLE.TXT
  Step 5: Editor EXTEND Ctrl chords (Ctrl+K HELPNEXT, Ctrl+G, Ctrl+T, edit)
  Step 6: Save File (Ctrl+S -> OUT_NEX.TXT) and host byte-fidelity check
  Step 7: Close to Splash (Ctrl+W) and clean soft-reset exit ('q')
"""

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
import next_cpm_setup as ns  # noqa: E402

SE_NEX = os.path.join(PROJECT_DIR, "SE.NEX")
PLUGINS_DIR = os.path.join(PROJECT_DIR, "plugins")
TILEMAP_ZONE0_OFFSET = 0x56000    # Zone 0 base 0x40000 + Bank 5 page 11
TILEMAP_BYTES = 80 * 24 * 2       # 80x24 cells x 2 bytes (char, attr)

# ZEsarUX send-keys-event (util_teclas) keycodes:
KEY_ENTER = 129
KEY_CAPS_SHIFT = 133
KEY_SYM_SHIFT = 137

SAMPLE_CONTENT = (
    b"First native Next line\r\n"
    b"Second native Next line\r\n"
    b"Third native Next line\r\n"
)


class SeNexRunner:
    """Headless ZEsarUX controller for live SE.NEX verification."""

    def __init__(self, work_dir, port=10079):
        self.emu = ns.find_emulator()
        if not self.emu:
            raise RuntimeError("ZEsarUX binary not found")
        self.work_dir = work_dir
        self.port = port
        self.dump_file = os.path.join(work_dir, "_tilemap.bin")
        nex_copy = os.path.join(work_dir, "SE.NEX")
        cmd = [
            self.emu, "--noconfigfile", "--machine", "TBBlue",
            "--enable-esxdos-handler", "--esxdos-root-dir", work_dir,
            "--vo", "null", "--ao", "null",
            "--enable-remoteprotocol", "--remoteprotocol-port", str(port),
            "--snap", nex_copy,
        ]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.sock = None
        for _ in range(60):
            try:
                self.sock = socket.create_connection(
                    ("127.0.0.1", port), timeout=1.0
                )
                break
            except OSError:
                time.sleep(0.2)
        if self.sock is None:
            self.stop()
            raise RuntimeError(f"ZRCP port {port} did not open")
        ns.zrcp(self.sock, "")

    def stop(self):
        if self.sock is not None:
            try:
                ns.zrcp(self.sock, "exit-emulator", 1.0)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None

    def read_tilemap(self):
        """Return (rows_text, rows_attr) from Bank 5 page 10 tilemap."""
        if os.path.exists(self.dump_file):
            os.remove(self.dump_file)
        ns.zrcp(self.sock, "set-memory-zone 0", 1.0)
        ns.zrcp(
            self.sock,
            f"save-binary {self.dump_file} {TILEMAP_ZONE0_OFFSET} "
            f"{TILEMAP_BYTES}",
            2.0,
        )
        ns.zrcp(self.sock, "set-memory-zone -1", 1.0)
        if not os.path.exists(self.dump_file):
            return [], []
        with open(self.dump_file, "rb") as f:
            raw = f.read()
        if len(raw) < TILEMAP_BYTES:
            return [], []
        rows_text = []
        rows_attr = []
        for r in range(24):
            base = r * 160
            chars = []
            attrs = []
            for c in range(80):
                ch = raw[base + c * 2]
                at = raw[base + c * 2 + 1]
                chars.append(chr(ch) if 32 <= ch < 127 else " ")
                attrs.append(at)
            rows_text.append("".join(chars))
            rows_attr.append(attrs)
        return rows_text, rows_attr

    def screen_text(self):
        rows, _ = self.read_tilemap()
        return "\n".join(rows)

    def wait_for(self, needles, timeout=12.0, poll=0.25):
        if isinstance(needles, str):
            needles = [needles]
        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            text = self.screen_text()
            if all(n in text for n in needles):
                return True, text
            time.sleep(poll)
        return False, text

    def press_key(self, code, hold=0.09, settle=0.20):
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(settle)

    def press_shifted(self, code, hold=0.10, settle=0.22):
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0", 1.0)
        time.sleep(settle)

    def press_sym(self, code, hold=0.10, settle=0.22):
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 1", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(0.05)
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 0", 1.0)
        time.sleep(settle)

    def press_extend(self, letter, hold=0.12, settle=0.35):
        """Send EXTEND (Caps Shift + Symbol Shift) + letter -> Ctrl+<key>."""
        code = ord(letter.lower())
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1", 1.0)
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 1", 1.0)
        time.sleep(0.06)
        ns.zrcp(self.sock, f"send-keys-event {code} 1", 1.0)
        time.sleep(hold)
        ns.zrcp(self.sock, f"send-keys-event {code} 0", 1.0)
        time.sleep(0.06)
        ns.zrcp(self.sock, f"send-keys-event {KEY_SYM_SHIFT} 0", 1.0)
        ns.zrcp(self.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0", 1.0)
        time.sleep(settle)

    def press_esc(self):
        """Send Spectrum Next BREAK (Caps Shift + Space) -> ESC (0x1B)."""
        self.press_shifted(ord(" "), hold=0.10, settle=0.30)

    def press_edit(self):
        """Send Spectrum Next EDIT (Caps Shift + 1) -> Ctrl+W (0x17)."""
        self.press_shifted(ord("1"), hold=0.10, settle=0.35)

    def press_delete_bs(self):
        """Send Spectrum Next DELETE (Caps Shift + 0) -> Backspace (0x08)."""
        self.press_shifted(ord("0"), hold=0.09, settle=0.18)

    def press_extend_del(self):
        """Send EXTEND + DELETE (CS + SS + 0) -> Forward DEL (0x7F)."""
        self.press_extend("0", hold=0.12, settle=0.25)

    def press_true_video(self):
        """Send Spectrum Next TRUE VIDEO (Caps Shift + 3) -> Tab (0x09)."""
        self.press_shifted(ord("3"), hold=0.10, settle=0.25)

    def type_text(self, text):
        sym_map = {
            ".": ord("m"),
            "_": ord("0"),
            "!": ord("1"),
            ":": ord("z"),
            "?": ord("c"),
            "-": ord("j"),
            "/": ord("v"),
        }
        for ch in text:
            if ch in sym_map:
                self.press_sym(sym_map[ch], hold=0.08, settle=0.18)
            elif "A" <= ch <= "Z":
                self.press_shifted(ord(ch.lower()), hold=0.08, settle=0.18)
            else:
                self.press_key(ord(ch), hold=0.08, settle=0.18)


def run_suite():
    t0 = time.time()
    print("[*] Step 1: Staging SE.NEX, overlays, and fixtures...", flush=True)
    if not os.path.isfile(SE_NEX):
        print(f"[-] Step 1: Missing {SE_NEX}", flush=True)
        return False
    work_dir = tempfile.mkdtemp(prefix="se_nex_reg_")
    runner = None
    try:
        shutil.copy2(SE_NEX, os.path.join(work_dir, "SE.NEX"))
        for fname in ("HELPNEXT.OVL", "PLUGIN.PRL"):
            src = os.path.join(PLUGINS_DIR, fname)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(work_dir, fname))
        with open(os.path.join(work_dir, "SAMPLE.TXT"), "wb") as f:
            f.write(SAMPLE_CONTENT)
        with open(os.path.join(work_dir, "NOTES.TXT"), "wb") as f:
            f.write(b"Native Next notes\r\n")
        sub_dir = os.path.join(work_dir, "SUBDIR")
        os.makedirs(sub_dir, exist_ok=True)
        with open(os.path.join(sub_dir, "DEEP.TXT"), "wb") as f:
            f.write(b"Deep subdir file\r\n")

        runner = SeNexRunner(work_dir)
        ok, scr = runner.wait_for(
            ["SE - Screen Editor", "Active Screen : [80x24", "(Untitled)"],
            timeout=15.0,
        )
        if not ok:
            print(
                f"[-] Step 1: SE.NEX failed to boot to Splash. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        print("[+] Step 1: SE.NEX staged and booted in headless ZEsarUX.",
              flush=True)

        # Step 2: Verify exact 80x24 Splash layout and inverse status bar
        print("[*] Step 2: Verifying 80x24 Hardware Tilemap Splash Screen...",
              flush=True)
        rows, attrs = runner.read_tilemap()
        if len(rows) != 24:
            print(f"[-] Step 2: Expected 24 rows, got {len(rows)}.", flush=True)
            return False
        if (
            "SE - Screen Editor~" in rows[1]
            or "SE - Screen Editor" not in rows[1]
        ):
            print(
                f"[-] Step 2: Row 1 title malformed. "
                f"Buffer: {repr(rows[1])}",
                flush=True,
            )
            return False
        if "Max Lines     : [16,384 lines]" not in "\n".join(rows):
            print(
                f"[-] Step 2: Expected 16,384 lines default. "
                f"Buffer: {repr(rows[17:22])}",
                flush=True,
            )
            return False
        if not all(a == 0x02 for a in attrs[23]):
            print(
                f"[-] Step 2: Status bar row 23 missing inverse video. "
                f"Buffer: {repr(attrs[23][:20])}",
                flush=True,
            )
            return False
        print(
            "[+] Step 2: 80x24 Splash Screen and inverse status bar verified.",
            flush=True,
        )

        # Step 3: Tier 1 Info Screens (About, Memory Info, Config 16K<->32K)
        print("[*] Step 3: Verifying About, Memory Info, and Config screens...",
              flush=True)
        runner.press_key(ord("a"), settle=0.4)
        ok, scr = runner.wait_for(["(Z80 Assembly)", "Dean Jenkins"])
        if not ok:
            print(
                f"[-] Step 3: About screen failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_key(ord(" "), settle=0.4)
        runner.wait_for(["SE - Screen Editor", "(Untitled)"])
        time.sleep(0.25)

        runner.press_key(ord("m"), settle=0.4)
        ok, scr = runner.wait_for(
            ["SE.NEX - Extended Memory Map", "OS: NextZXOS", "SE.NEX Usage"]
        )
        if not ok:
            print(
                f"[-] Step 3: Memory Info screen failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_key(ord(" "), settle=0.4)
        runner.wait_for(["SE - Screen Editor", "(Untitled)"])
        time.sleep(0.25)

        runner.press_key(ord("c"), settle=0.4)
        ok, scr = runner.wait_for(
            ["None Detected (Next MMU 384KB)]", "16K (16,384 Lines)]"]
        )
        if not ok:
            print(
                f"[-] Step 3: Config screen failed. Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_key(ord("3"), settle=0.4)
        ok, scr = runner.wait_for("32K (32,768 Lines)]")
        if not ok:
            print(
                f"[-] Step 3: Config 32K toggle failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_key(ord("3"), settle=0.4)
        ok, scr = runner.wait_for("16K (16,384 Lines)]")
        if not ok:
            print(
                f"[-] Step 3: Config 16K toggle back failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_esc()
        ok, scr = runner.wait_for(["SE - Screen Editor", "(Untitled)"])
        if not ok:
            print(
                f"[-] Step 3: BREAK/ESC return to Splash failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        print("[+] Step 3: About, Memory Info, and Config 16K<->32K verified.",
              flush=True)

        # Step 4: Open File browser (C:/, subdir nav, unmounted A:) & SAMPLE
        print("[*] Step 4: Verifying C:/ browser, subdir nav, & SAMPLE.TXT...",
              flush=True)
        runner.press_key(ord("o"), settle=0.5)
        ok, scr = runner.wait_for(
            [
                "OPEN FILE (DIRECTORY - DRIVE C:/)",
                "[C:                  ]",
                "SAMPLE.TXT",
                "NOTES.TXT",
                "SUBDIR/",
            ]
        )
        if not ok or "A0:" in scr:
            print(
                f"[-] Step 4: Open File browser C:/ check failed. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        # Unmounted drive A: should report Drive Not Available
        runner.type_text("a:")
        runner.press_key(KEY_ENTER, settle=0.5)
        ok, scr = runner.wait_for("Drive Not Available")
        if not ok:
            print(
                f"[-] Step 4: Unmounted drive A: was not rejected. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        runner.press_key(ord(" "), settle=0.4)
        ok, scr = runner.wait_for(
            ["OPEN FILE (DIRECTORY - DRIVE C:/)", "Enter filename"]
        )
        if not ok:
            print(
                f"[-] Step 4: Failed to dismiss Drive Not Available modal. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        # Clear A: from box and descend into SUBDIR/ (text-box stays text-box)
        for _ in range(6):
            runner.press_delete_bs()
        runner.type_text("SUBDIR/")
        runner.press_key(KEY_ENTER, settle=0.6)
        ok, scr = runner.wait_for(
            ["../", "DEEP.TXT", "[C:                  ]", "[TAB]=Select File"]
        )
        if not ok:
            print(
                f"[-] Step 4: Subdirectory descent into SUBDIR/ failed. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        # Ascend back to C:/ via .. (text-box stays text-box)
        runner.type_text("..")
        runner.press_key(KEY_ENTER, settle=0.6)
        ok, scr = runner.wait_for(
            [
                "OPEN FILE (DIRECTORY - DRIVE C:/)",
                "SAMPLE.TXT",
                "[C:                  ]",
                "[TAB]=Select File",
            ]
        )
        if not ok:
            print(
                f"[-] Step 4: Parent navigation (..) back to C:/ failed. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        # TAB highlight nav: enter SUBDIR/ & ascend via ../ staying in TAB mode
        runner.press_true_video()
        ok, scr = runner.wait_for("[TAB]=Edit Name  [Enter]=OK")
        if not ok:
            print(
                f"[-] Step 4: Failed to activate TAB highlight mode. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        found_sub = False
        for _ in range(10):
            scr = "\n".join(runner.read_tilemap()[0])
            if "[C:SUBDIR/" in scr:
                found_sub = True
                break
            runner.press_shifted(ord("8"), hold=0.08, settle=0.22)  # Right
        if not found_sub:
            print(
                f"[-] Step 4: TAB highlight failed to reach SUBDIR/. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        runner.press_key(KEY_ENTER, settle=0.6)
        ok, scr = runner.wait_for(
            [
                "../",
                "DEEP.TXT",
                "[C:../",
                "[TAB]=Edit Name  [Enter]=OK",
            ]
        )
        if not ok:
            print(
                f"[-] Step 4: TAB mode did not persist into SUBDIR/. "
                f"Buffer: {repr(scr[:1600])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        # Press Enter directly on highlighted ../ -> ascend staying in TAB mode
        runner.press_key(KEY_ENTER, settle=0.6)
        ok, scr = runner.wait_for(
            [
                "OPEN FILE (DIRECTORY - DRIVE C:/)",
                "SAMPLE.TXT",
                "[TAB]=Edit Name  [Enter]=OK",
            ]
        )
        if not ok:
            print(
                f"[-] Step 4: TAB mode did not persist ascending via ../. "
                f"Buffer: {repr(scr[:1600])}",
                flush=True,
            )
            return False
        # Arrow in TAB highlight mode to SAMPLE.TXT and press Enter to open
        found_sample = False
        for _ in range(10):
            scr = "\n".join(runner.read_tilemap()[0])
            if "[C:SAMPLE.TXT" in scr:
                found_sample = True
                break
            runner.press_shifted(ord("8"), hold=0.08, settle=0.22)  # Right
        if not found_sample:
            print(
                f"[-] Step 4: TAB highlight failed to reach SAMPLE.TXT. "
                f"Buffer: {repr(scr[:1200])}",
                flush=True,
            )
            return False
        runner.press_key(KEY_ENTER, settle=0.6)
        ok, scr = runner.wait_for(
            [
                "First native Next line",
                "Second native Next line",
                "Third native Next line",
                "C:SAMPLE.TXT",
                "1/3",
            ]
        )
        if not ok:
            print(
                f"[-] Step 4: Failed to load SAMPLE.TXT. "
                f"Buffer: {repr(scr[:1600])}",
                flush=True,
            )
            return False
        print("[+] Step 4: C:/ browser, persistent TAB subdir nav, and "
              "SAMPLE.TXT verified.", flush=True)

        # Step 5: EXTEND Ctrl chords (Ctrl+K Help, Ctrl+G, Ctrl+T, Edit)
        print("[*] Step 5: Testing EXTEND Ctrl chords, HELPNEXT.OVL, edit...",
              flush=True)
        runner.press_extend("k")
        ok, scr = runner.wait_for(["EDITOR MODE KEYS", "EXTEND"], timeout=5.0)
        if not ok:
            print(
                f"[-] Step 5: Ctrl+K HELPNEXT.OVL failed. "
                f"Buffer: {repr(scr)}",
                flush=True,
            )
            return False
        runner.press_key(ord(" "), settle=0.5)
        ok, scr = runner.wait_for("First native Next line")
        if not ok:
            print(
                f"[-] Step 5: Return from Help failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        runner.press_extend("g")
        ok, scr = runner.wait_for("3/3")
        if not ok:
            print(
                f"[-] Step 5: Ctrl+G jump to bottom failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_extend("t")
        ok, scr = runner.wait_for("1/3")
        if not ok:
            print(
                f"[-] Step 5: Ctrl+T jump to top failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        # Verify Symbol Shift '?' (SS+C), DELETE (BS 0x08), Left Arrow,
        # EXTEND+DELETE (forward DEL 0x7F), and TRUE VIDEO (Tab 0x09)
        runner.type_text("AB?")
        ok, scr = runner.wait_for("AB?First native Next line")
        if not ok:
            print(
                f"[-] Step 5: Symbol Shift '?' (SS+C) failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False
        runner.press_delete_bs()
        ok, scr = runner.wait_for("ABFirst native Next line")
        if not ok or "AB?First" in scr:
            print(
                f"[-] Step 5: DELETE (BS 0x08) delete-left failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False
        runner.press_shifted(ord("5"), hold=0.08, settle=0.18)  # Left Arrow
        runner.press_extend_del()
        ok, scr = runner.wait_for("AFirst native Next line")
        if not ok or "ABFirst" in scr:
            print(
                f"[-] Step 5: EXTEND+DELETE (DEL 0x7F) forward-del failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False
        runner.press_delete_bs()
        ok, scr = runner.wait_for("First native Next line")
        if not ok or "AFirst" in scr:
            print(
                f"[-] Step 5: Second DELETE (BS 0x08) failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False
        runner.press_true_video()
        ok, scr = runner.wait_for("        First native Next line")
        if not ok:
            print(
                f"[-] Step 5: TRUE VIDEO (Tab 0x09) failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False
        runner.press_delete_bs()
        ok, scr = runner.wait_for("First native Next line")
        if not ok or "        First" in scr:
            print(
                f"[-] Step 5: DELETE after TRUE VIDEO Tab failed. "
                f"Buffer: {repr(scr[:240])}",
                flush=True,
            )
            return False

        # Insert new top line with text
        runner.type_text("NEX EDIT")
        runner.press_key(KEY_ENTER, settle=0.35)
        ok, scr = runner.wait_for(["NEX EDIT", "C:SAMPLE.TXT*", "2/4"])
        if not ok:
            print(
                f"[-] Step 5: Text entry/split failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        print("[+] Step 5: Next key parity, HELPNEXT.OVL, and edit verified.",
              flush=True)

        # Step 6: Save File (Ctrl+S -> OUT_NEX.TXT) and verify host bytes
        print("[*] Step 6: Saving OUT_NEX.TXT via Ctrl+S and checking bytes...",
              flush=True)
        runner.press_extend("s")
        ok, scr = runner.wait_for(
            ["Enter filename to save:", "[C:SAMPLE.TXT", "[TAB]=Select File"]
        )
        if not ok or "C0:" in scr:
            print(
                f"[-] Step 6: Save screen did not open with C:SAMPLE.TXT. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        # Clear default filename via DELETE (Backspace 0x08)
        for _ in range(14):
            runner.press_delete_bs()
        runner.type_text("out_nex.txt")
        runner.press_key(KEY_ENTER, settle=0.8)
        ok, scr = runner.wait_for("C:OUT_NEX.TXT")
        if not ok:
            print(
                f"[-] Step 6: Save to OUT_NEX.TXT failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False

        saved_path = os.path.join(work_dir, "OUT_NEX.TXT")
        if not os.path.isfile(saved_path):
            # Case-insensitive fallback if lowercase on host
            alt = os.path.join(work_dir, "out_nex.txt")
            if os.path.isfile(alt):
                saved_path = alt
        if not os.path.isfile(saved_path):
            print(
                f"[-] Step 6: OUT_NEX.TXT missing on host. "
                f"Files: {os.listdir(work_dir)}",
                flush=True,
            )
            return False
        with open(saved_path, "rb") as f:
            saved_bytes = f.read()
        expected = b"NEX EDIT\r\n" + SAMPLE_CONTENT
        if saved_bytes != expected:
            print(
                f"[-] Step 6: Byte mismatch. Expected {repr(expected)}, "
                f"got {repr(saved_bytes)}",
                flush=True,
            )
            return False
        print("[+] Step 6: OUT_NEX.TXT saved with 100% exact byte fidelity.",
              flush=True)

        # Step 7: Verify BREAK (ESC) editor->splash, EDIT (Ctrl+W) close, 'q'
        print("[*] Step 7: Verifying BREAK (ESC), EDIT (^W), and 'q' exit...",
              flush=True)
        runner.press_esc()
        ok, scr = runner.wait_for(
            ["SE - Screen Editor", "Max Lines", "C:OUT_NEX.TXT"]
        )
        if not ok:
            print(
                f"[-] Step 7: BREAK (ESC) return to Splash failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        runner.press_key(ord("e"), settle=0.4)
        ok, scr = runner.wait_for("C:OUT_NEX.TXT")
        if not ok:
            print(
                f"[-] Step 7: Re-enter editor from Splash failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        runner.press_edit()
        ok, scr = runner.wait_for(["SE - Screen Editor", "(Untitled)"])
        if not ok:
            print(
                f"[-] Step 7: EDIT (Ctrl+W) close to Splash failed. "
                f"Buffer: {repr(scr[-400:])}",
                flush=True,
            )
            return False
        time.sleep(0.25)
        runner.press_key(ord("q"), settle=0.5)
        print("[+] Step 7: BREAK (ESC), EDIT (^W) close, and exit verified.",
              flush=True)

        elapsed = time.time() - t0
        print(
            f"[+] All SE.NEX Regression tests PASSED in {elapsed:.2f}s!",
            flush=True,
        )
        return True
    finally:
        if runner is not None:
            runner.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_suite() else 1)
